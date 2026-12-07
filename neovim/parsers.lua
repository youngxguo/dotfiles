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
assert(ts.update():wait(300000), "nvim-treesitter: updating parsers failed")
