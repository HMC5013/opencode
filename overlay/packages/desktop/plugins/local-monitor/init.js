// 本地模型状态栏：每 2 秒读取本地路由的 /stats，在窗口底部显示
// 驻留模型、显存、GPU 利用率/温度、内存与模型切换次数。
// 路由未启动时显示提示，不阻塞会话。

const plugin = require("@opencode/plugin");
const ui = require("@opencode/ui");

module.exports = plugin.defineWindow((ctx) => {
    const Http = ctx.GetService("Http");
    const Theme = ctx.GetService("Theme");
    const changed = ctx.CreateSignal();
    let stats = null;
    let polling = false;

    async function poll() {
        if (polling) return;
        polling = true;
        try {
            const res = await Http.FetchAsync({
                url: "http://127.0.0.1:11435/stats",
                timeout: 3,
            });
            stats = res && res.ok ? res.json : null;
        } catch (e) {
            stats = null;
        }
        polling = false;
        changed.Fire();
        setTimeout(poll, 2000);
    }
    poll();

    function label() {
        if (!stats) return "本地路由未启动（先运行 start.bat）";
        const parts = [];
        parts.push("Auto: " + (stats.resident || stats.model || "未驻留"));
        if (stats.vram_used_gb != null) {
            parts.push("显存 " + stats.vram_used_gb + "/" + stats.vram_total_gb + "G");
        }
        if (stats.cpu_pct != null) parts.push("CPU " + stats.cpu_pct + "%");
        if (stats.gpu_util != null) parts.push("GPU " + stats.gpu_util + "%");
        if (stats.gpu_temp != null) parts.push(stats.gpu_temp + "°C");
        if (stats.mem_used_pct != null) parts.push("内存 " + stats.mem_used_pct + "%");
        if (stats.switches != null) parts.push("切换 " + stats.switches + " 次");
        return parts.join("  |  ");
    }

    ctx.AddSlot({
        id: "bar",
        at: "window.bottom",
        render: (v, props) => {
            const dark = Theme.IsDark();
            const ink = ui.hex(dark ? "#ffffffa7" : "#171717b3");
            return ui.row({ px: 10, py: 4, gap: 8 }, [
                ui.text(label(), {
                    size: 11,
                    mono: true,
                    tabular: true,
                    color: ink,
                    noWrap: true,
                    dir: "ltr",
                }),
            ]);
        },
    });
});
