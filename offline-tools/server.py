from mcp.server.fastmcp import FastMCP

from toolkit.api_docs import document_tools
from toolkit.migration import reconcile
from toolkit.standup import standup
from toolkit.terraform import review_plan

server = FastMCP("Offline engineering tools")
for fn in (reconcile, standup, document_tools, review_plan):
    server.tool()(fn)

if __name__ == "__main__":
    server.run(transport="stdio")
