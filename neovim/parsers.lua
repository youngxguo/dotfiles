-- install.py runs this as `nvim -u init.lua -l parsers.lua`. `-l` exits non-zero
-- on a Lua error; a headless `-c` command prints the error and exits 0.
local ts = require("nvim-treesitter")

-- What a fresh machine starts with: the languages this config formats or
-- renders. Any other parser installs on first use (plugins/treesitter.lua).
local parsers = {
  "css",
  "javascript",
  "json",
  "lua",
  "markdown",
  "markdown_inline",
  "python",
  "tsx",
  "typescript",
}

-- install() and update() are async and resolve to false when a parser failed.
assert(ts.install(parsers):wait(300000), "nvim-treesitter: installing parsers failed")
-- lazy-lock.json pins the plugin and the plugin pins each parser's revision,
-- so this moves the parsers already installed to the revisions it names.
assert(ts.update():wait(300000), "nvim-treesitter: updating parsers failed")
