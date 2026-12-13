import {execFileSync} from "node:child_process"
import {readFileSync} from "node:fs"
import {join} from "node:path"
const live = (tool, args) => ["shell", "bash"].includes(tool)
  && args.command?.trim() === "python tests/cart.py live"

export default {
  id: "yupe.evidence-gate",
  server: async ({directory}) => {
    const calls = new Map()
    return {
      "tool.execute.before": async ({tool, callID}, {args}) => {
        if (live(tool, args)) calls.set(callID, Date.now() / 1000)
      },
      "tool.execute.after": async ({tool, args, callID}, output) => {
        if (!live(tool, args)) return
        const start = calls.get(callID)
        calls.delete(callID)
        if (output.metadata?.exit !== 0) throw Error("EVID-001: live завершился без успеха")
        let data
        try {
          data = JSON.parse(readFileSync(join(directory, "evidence/run.json"), "utf8"))
        } catch {
          throw Error("EVID-001: файл evidence/run.json отсутствует или повреждён")
        }
        if (!start || !Number.isFinite(data.started) || data.started < start
            || !Number.isFinite(data.finished) || data.finished < data.started) {
          throw Error("EVID-001: улика не относится к текущему вызову live")
        }
        if (!Array.isArray(data.steps) || data.steps.length !== 7) {
          throw Error("EVID-001: неполный прогон")
        }
        output.output += "\n" + execFileSync("python", ["tests/cart.py", "gate"],
          {cwd: directory, encoding: "utf8", timeout: 15000})
      },
    }
  },
}
