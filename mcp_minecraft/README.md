# mcp_minecraft

The MCP server itself. Dependencies: numpy and Pillow (world reading and rendering); no MCP SDK needed.

- `mcp_server.py` — MCP protocol (JSON-RPC over stdin/stdout) and the tool list.
- `mc.py` — finds the game and Java, runs the server, RCON client, reads blocks from world files, renders, datapacks.
- `nbt.py` — NBT and `.mca` region reading/writing.
- `worldfiles.py` — offline save copying, file locks and staged directory replacement.
- `blockcolors.py` — block colours for quick previews.

Installation and usage: see the [main README](../README.md) ([Русский](../README.ru.md)).
