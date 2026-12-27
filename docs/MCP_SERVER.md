# MediaDuplicateManager MCP server

`app/mcp_server.py`, stdio, standard library only (no `pip install` needed).

## Tools
| Tool | Effect |
|---|---|
| get_status, find_files, list_duplicates, get_group, get_history | read only |
| plan_organize | preview of the sorting, moves nothing |
| mark_files | sets remove/keep marks; only if `MDM_ALLOW_WRITE=true`; every group keeps one file |

No tool moves or deletes files.

## Claude Desktop
Double-click `dist/MediaDuplicateManager_MCP.mcpb` (or Settings > Extensions >
install from file), check the two paths, install and enable.
The `.zip` next to it has the same content.

## Claude Code
Run once in a Windows terminal:

    claude mcp add --scope user media-duplicate-manager -- "C:\Users\mail\AI_Coworker_Claude\Tools_Central\Python\python\python.exe" "C:\Temp\AI Modell\Workspace\MediaDuplicateManager\app\mcp_server.py"

Check with `/mcp`. To allow marking, add `--env MDM_ALLOW_WRITE=true` before the `--`.
