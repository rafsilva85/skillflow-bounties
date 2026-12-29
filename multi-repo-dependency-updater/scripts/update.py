"""Plan a direct npm dependency change across independent project roots."""
import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

FILES = ("package.json", "package-lock.json")
SECTIONS = ("dependencies", "devDependencies")
REGISTRY = "https://registry.npmjs.org/"
PART = r"[a-z0-9][a-z0-9._-]*"
VERSION = r"(?:0|[1-9][0-9]{0,14})"
RELEASE = rf"{VERSION}\.{VERSION}\.{VERSION}"
SPEC = re.compile(rf"([~^]?)({RELEASE})")


class InvalidManifest(ValueError):
    """A parsed project file does not have the expected structure."""


def parse_target(text):
    name, _, version = text.rpartition("@")
    if not (re.fullmatch(rf"(?:@{PART}/)?{PART}", name)
            and len(name) <= 214 and re.fullmatch(RELEASE, version)):
        raise argparse.ArgumentTypeError("Use name@1.2.3 or @scope/name@1.2.3")
    return name, version


def semver(value):
    return tuple(map(int, value.split(".")))


def satisfies(spec, version):
    """Compare stable, fully specified npm pins, caret and tilde ranges."""
    prefix, start = spec.groups()
    low, current = semver(start), semver(version)
    if not prefix:
        return low == current
    # A caret keeps the first non-zero component and everything before it.
    fixed = 2 if prefix == "~" else next((i + 1 for i, v in enumerate(low) if v), 3)
    return low <= current and current[:fixed] == low[:fixed]


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return obj


def decode(raw):
    obj = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    if not isinstance(obj, dict):
        raise InvalidManifest("Expected a JSON object")
    return obj


def read_pair(root):
    pair = []
    for filename in FILES:
        path = root / filename
        if not stat.S_ISREG(path.lstat().st_mode):
            raise ValueError(f"{filename} must be a regular file, not a symlink")
        pair.append(path.read_bytes())
    return tuple(pair)


def project_pair(root):
    # npm gives shrinkwrap precedence over package-lock.json. Recheck the
    # project context after staging and between the two file replacements.
    if any(os.path.lexists(root / path) for path in (
        ".npmrc", "npm-shrinkwrap.json", "pnpm-lock.yaml", "yarn.lock", "bun.lock", "bun.lockb"
    )):
        raise ValueError("Custom npm settings or another lockfile require manual review")
    return read_pair(root)


def check_source(package):
    # A staging directory must not resolve local paths or run Git fetches.
    if package.get("link"):
        raise ValueError("Linked packages need a project-specific update")
    source = package.get("resolved")
    if source and (not isinstance(source, str) or not source.startswith(REGISTRY)
                   or urlsplit(source).query or urlsplit(source).fragment):
        raise ValueError("Only public npm registry tarballs are supported")
    for field in (*SECTIONS, "optionalDependencies", "peerDependencies"):
        deps = package.get(field, {})
        if not isinstance(deps, dict):
            raise InvalidManifest(f"Invalid {field}")
        for spec in deps.values():
            if not isinstance(spec, str) or re.search(r"[:/\\]", spec):
                raise ValueError("Non-registry or aliased dependency requires manual review")


def validate(manifest, lock):
    if manifest.get("workspaces") or manifest.get("overrides"):
        raise ValueError("Workspaces and overrides need a separate review")
    if str(manifest.get("packageManager", "npm")).split("@")[0] != "npm":
        raise ValueError("Expected an npm project")
    packages = lock.get("packages")
    if lock.get("lockfileVersion") != 3 or not isinstance(packages, dict) or "" not in packages:
        raise ValueError("Expected an npm v3 package lock with a root entry")
    check_source(manifest)
    for path, package in packages.items():
        if not isinstance(package, dict) or (path and not path.startswith("node_modules/")):
            raise ValueError("Unsupported lockfile entry")
        check_source(package)
    for section in (*SECTIONS, "optionalDependencies", "peerDependencies"):
        if manifest.get(section, {}) != packages[""].get(section, {}):
            raise ValueError(f"Manifest and lockfile disagree in {section}")
    return packages


def run_npm(directory, args, cache, online):
    # Do not inherit project npm config, credentials or Node preload settings.
    env = {"PATH": os.environ["PATH"], "HOME": str(directory)}
    flags = [
        "--ignore-scripts", "--strict-peer-deps", "--no-audit", "--no-fund",
        "--no-update-notifier", "--fetch-retries=0", "--loglevel=error",
        f"--cache={cache}", f"--registry={REGISTRY}",
        f"--userconfig={directory / 'user.npmrc'}",
        f"--globalconfig={directory / 'global.npmrc'}",
    ]
    if not online:
        flags.append("--offline")
    result = subprocess.run(
        ["npm", *args, *flags], cwd=directory, env=env, timeout=120, check=False,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
    )
    if result.returncode:
        # Do not copy package URLs, tokens or npm log paths into the plan.
        code = re.search(rb"\b(E[A-Z0-9_]{3,30})\b", result.stderr)
        reason = code[1].decode() if code else str(result.returncode)
        raise ValueError(f"npm {args[0]} failed ({reason})")


def edit_spec(raw, name, previous, proposed):
    # Preserve key order, line endings and every byte outside the chosen value.
    key = re.escape(json.dumps(name).encode())
    value = re.escape(json.dumps(previous).encode())
    updated, matches = re.subn(
        rb"(" + key + rb"\s*:\s*)" + value,
        lambda match: match[1] + json.dumps(proposed).encode(), raw,
    )
    if matches != 1:
        raise ValueError("Cannot replace the version unambiguously")
    return updated


def resolve(before, name, target, section, prefix, cache, online):
    with tempfile.TemporaryDirectory(prefix="dependency-plan-") as tmp:
        work = Path(tmp)
        for filename, raw in zip(FILES, before):
            (work / filename).write_bytes(raw)
        run_npm(work, [
            "install", f"{name}@{target}", "--package-lock-only",
            "--save-dev" if section == "devDependencies" else "--save-prod",
            f"--save-prefix={prefix}" if prefix else "--save-exact",
        ], cache, online)
        manifest = decode(before[0])
        old = manifest[section][name]
        updated = edit_spec(before[0], name, old, prefix + target)
        manifest[section][name] = prefix + target
        if decode(updated) != manifest or decode((work / FILES[0]).read_bytes()) != manifest:
            raise ValueError("Unexpected changes to package.json")
        (work / FILES[0]).write_bytes(updated)
        lock = (work / FILES[1]).read_bytes()
        packages = validate(manifest, decode(lock))
        if packages.get(f"node_modules/{name}", {}).get("version") != target:
            raise ValueError("npm resolved a different version")
        run_npm(work, ["ci", "--dry-run"], cache, online)
        return updated, lock


def fingerprint(root, before, after):
    digest = hashlib.sha256()
    for field in (os.fsencode(root), *before, *after):
        digest.update(len(field).to_bytes(8, "big"))
        digest.update(field)
    return digest.hexdigest()


def replace_file(path, data):
    staged = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
            staged = Path(temp.name)
            temp.write(data)
            os.fchmod(temp.fileno(), stat.S_IMODE(path.stat().st_mode))
        os.replace(staged, path)
    except BaseException:
        if staged is not None:
            staged.unlink(missing_ok=True)
        raise


def apply_pair(root, before, after):
    if project_pair(root) != before:
        raise ValueError("Files changed during resolution. Run a fresh plan")
    replace_file(root / FILES[0], after[0])
    try:
        if project_pair(root) != (after[0], before[1]):
            raise ValueError("Files changed while applying the update")
        replace_file(root / FILES[1], after[1])
    except BaseException:
        # Restore only a first write we can still identify as ours.
        manifest = root / FILES[0]
        if stat.S_ISREG(manifest.lstat().st_mode) and manifest.read_bytes() == after[0]:
            replace_file(manifest, before[0])
        raise


def inspect_project(root, args, approvals):
    name, target = args.target
    before = project_pair(root)
    manifest = decode(before[0])
    packages = validate(manifest, decode(before[1]))
    sections = [key for key in SECTIONS if name in manifest.get(key, {})]
    if not sections:
        return {"status": "skipped", "reason": "Not a direct dependency"}
    if len(sections) != 1 or any(name in manifest.get(s, {}) for s in
                                 ("optionalDependencies", "peerDependencies")):
        raise ValueError("Dependency has multiple roles")
    section = sections[0]
    spec = SPEC.fullmatch(manifest[section][name])
    current = packages.get(f"node_modules/{name}", {}).get("version", "")
    if not spec or not isinstance(current, str) or not re.fullmatch(RELEASE, current):
        raise ValueError("Expected a stable pin, caret or tilde range with a locked version")
    if not satisfies(spec, current):
        raise ValueError("The locked version does not match the dependency range")
    result = {"section": section, "from": current, "to": target}
    if current == target:
        return dict(result, status="unchanged")
    if semver(target) < semver(current):
        raise ValueError("Refusing to downgrade")
    if semver(current)[0] != semver(target)[0] and not args.allow_major:
        raise ValueError("Major upgrade requires --allow-major")
    result.update(from_spec=spec[0], to_spec=spec[1] + target)
    after = resolve(before, name, target, section, spec[1], args.cache, args.online)
    changed = decode(after[1])["packages"]
    result["lock_changes"] = [
        {"path": path, "from": packages.get(path, {}).get("version"),
         "to": changed.get(path, {}).get("version")}
        for path in sorted(set(packages) | set(changed))
        if path and packages.get(path) != changed.get(path)
    ]
    receipt = fingerprint(root, before, after)
    if receipt not in approvals:
        return dict(result, status="planned", review_id=receipt)
    apply_pair(root, before, after)
    approvals.remove(receipt)
    return dict(result, status="applied", review_id=receipt)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", type=parse_target, metavar="NAME@VERSION")
    parser.add_argument("projects", nargs="+", type=Path)
    parser.add_argument("--allow-major", action="store_true")
    parser.add_argument("--online", action="store_true", help="Permit public npm requests")
    parser.add_argument("--cache", type=Path, default=Path.home() / ".npm")
    parser.add_argument("--apply", action="append", default=[], metavar="REVIEW_ID")
    args = parser.parse_args(argv)
    approvals = set(args.apply)
    if any(not re.fullmatch(r"[a-f0-9]{64}", a) for a in approvals):
        parser.error("Each --apply needs the full review_id from a plan")
    args.cache = args.cache.resolve()
    roots = {}
    for path in args.projects:
        try:
            roots[path.resolve()] = None
        except (OSError, RuntimeError) as error:
            roots[path.absolute()] = str(error)
    if any(root == args.cache or root in args.cache.parents for root in roots):
        parser.error("The npm cache must be outside every project")
    results = []
    for root, problem in roots.items():
        try:
            if problem:
                raise ValueError(problem)
            result = inspect_project(root, args, approvals)
        except (OSError, ValueError, RecursionError, subprocess.TimeoutExpired) as error:
            result = {"status": "blocked", "reason": str(error)}
        results.append({"project": str(root), **result})
    print(json.dumps({"dependency": args.target[0], "projects": results,
                      "unmatched_approvals": len(approvals)}, indent=2))
    return int(bool(approvals) or any(r["status"] == "blocked" for r in results))


if __name__ == "__main__":
    sys.exit(main())
