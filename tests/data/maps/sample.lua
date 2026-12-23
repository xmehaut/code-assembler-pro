local kept1 = require("a")
local M = {}
function M.kept2(x, y) return hidden(x) end
function M:kept3(...)
  -- hidden
  local z = hidden(...)
  return z
end
local function kept4(x)
  return hidden(x)
end
M.kept5 = function(x) return hidden(x) end
M.kept6 = { kept7 = function() hidden() end, kept8 = 1 }
function M.kept9() end
return M
