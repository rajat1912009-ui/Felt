-- ================= Custom user configuration ========================

-- ==========Hypr DYnamic Cursors plugin=======================

if hl.plugin.dynamic_cursors then
    hl.config({
        plugin = {
            dynamic_cursors = {
--Set enabled here
                enabled = true,
-- Set mode here
                mode = "rotate",
--threshold of activation, dont change
                threshold = 6,


-- Rotate mode config
                rotate = {
                    length = 20,
                    offset = 0.0,
                },
--tilt mode config
                tilt = {
                    limit = 5000,
                    activation = "negative_quadratic",
                    window = 100,
                    full = 60,
                },
--stretch mode config
                stretch = {
                    limit = 3000,
                    activation = "quadratic",
                    window = 100,
                },
--shake mode config
                shake = {
                    enabled = true,
                    threshold = 10.0,
                    base = 4.0,
                    speed = 4.0,
                    influence = 0.0,
                    limit = 0.0,
                    timeout = 2000,
                    effects = false,
                    ipc = false,
                },
--hyprcursor 
                hyprcursor = {
                    nearest = 1,
                    enabled = true,
                    resolution = -1,
                    fallback = "clientside",
                },
            },
        },
    })
end


-- ===== Require blocks ==========

require("hypr-binds")
require("function-row")
