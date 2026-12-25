.mcp.json に次の内容を追記して。

"serena": {

    "command": "uvx",

    "args": [

      "--from", "git+https://github.com/oraios/serena@5e4f5cd173c7ff3eed37ee3f1de6c266b937c5dc",

      "serena", "start-mcp-server",

      "--project",

  "このプロジェクトに対応するように修正してください。",

      "--context", "claude-code",

      "--log-level", "INFO"

    ]

  }
