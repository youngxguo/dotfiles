local ts = require("nvim-treesitter")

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

assert(ts.install(parsers):wait(300000), "nvim-treesitter: installing parsers failed")
-- lazy-lock.json pins the plugin and the plugin pins each parser's revision,
-- so this moves the parsers already installed to the revisions it names.
assert(ts.update():wait(300000), "nvim-treesitter: updating parsers failed")
