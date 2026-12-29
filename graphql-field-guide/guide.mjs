import {
  getNamedType, isAbstractType, isInputObjectType, isInterfaceType,
  isObjectType, isRequiredArgument, isSpecifiedScalarType, parse, print, printType,
} from 'graphql';

// Keep all SDL, including multiline descriptions, inside Markdown code blocks.
function block(sdl) {
  return sdl.split('\n').map(line => '    ' + line).join('\n');
}

export function guide(schema, operation, fieldName) {
  const root = schema.getRootType(operation);
  if (!root) throw new Error('Schema has no ' + operation + ' root.');
  const field = root.getFields()[fieldName];
  if (!field) throw new Error('Unknown field on ' + root.name + '.');

  // Reuse GraphQL's printer for defaults, escaping and deprecation reasons.
  const definition = parse(printType(root)).definitions[0].fields
    .find(node => node.name.value === fieldName);
  const sections = ['# ' + operation + ' · ' + root.name + '.' + fieldName, block(print(definition))];
  if (field.args.length) {
    sections.push('## Arguments');
    sections.push(field.args.map(arg => {
      const rule = isRequiredArgument(arg) ? 'required'
        : arg.defaultValue !== undefined ? 'optional, has a default' : 'optional';
      return '- `' + arg.name + '` · `' + arg.type + '` · ' + rule;
    }).join('\n'));
  }

  // A growing Set is a work queue. Each named type enters it at most once.
  const types = new Set();
  function add(type) {
    const named = getNamedType(type);
    if (!isSpecifiedScalarType(named)) types.add(named);
  }
  function visitField(f) {
    add(f.type);
    for (const arg of f.args ?? []) add(arg.type);
  }
  visitField(field);
  for (const type of types) {
    sections.push('## ' + type.name, block(printType(type)));
    if (isObjectType(type) || isInterfaceType(type)) type.getInterfaces().forEach(add);
    if (isObjectType(type) || isInterfaceType(type) || isInputObjectType(type)) {
      Object.values(type.getFields()).forEach(visitField);
    }
    if (isAbstractType(type)) {
      const possible = schema.getPossibleTypes(type);
      possible.forEach(add);
      if (isInterfaceType(type)) {
        sections.push('Implementations: ' + (possible.map(t => '`' + t.name + '`').join(', ') || 'none'));
      }
    }
  }
  return sections.join('\n\n') + '\n';
}
