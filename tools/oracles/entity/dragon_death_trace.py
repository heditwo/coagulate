"""Records the death of a NoAI ender dragon on the lab vanilla server (deterministic: the death
moves the dragon up by 0.1F per tick and the experience comes at fixed ticks).

Run on the x570 under the lab lock:
  flock ~/.cache/coagulate/entity-lab/lab.lock python3 dragon_death_trace.py OUT.json
"""
import json, re, sys, subprocess, os, time
if __package__:
    from .traces import Rcon
else:
    from traces import Rcon

subprocess.run([os.path.expanduser("~/.cache/coagulate/entity-lab/start-server.sh")], check=True)
os.environ.setdefault("LAB_HOST", "localhost")
r = Rcon(25681, "entitylab")
X, Y, Z = 2000.5, 100.0, 2000.5
SEL = "@e[type=ender_dragon,x=2000,y=100,z=2000,distance=..200,limit=1]"
for c in ["forceload add 1984 1984 2016 2016", "tick freeze",
          "kill @e[type=ender_dragon]", "kill @e[type=experience_orb,x=2000,y=100,z=2000,distance=..300]",
          f"summon ender_dragon {X} {Y} {Z} {{NoAI:1b,Silent:1b,UUID:[I;1,2,3,4],Rotation:[0f,0f]}}",
          "tick step 1"]:
    r.cmd(c)
first = ""
for _ in range(100):
    first = r.cmd(f"data get entity {SEL}")
    if "Pos" in first:
        break
    r.cmd("tick step 1"); time.sleep(0.12)
r.cmd(f"damage {SEL} 1000 minecraft:explosion")
trace = []
for t in range(205):
    out = r.cmd("data get entity 00000001-0000-0002-0000-000300000004")
    if "Pos" not in out:
        trace.append(None)
    else:
        pos = re.search(r"Pos: \[([^\]]*)\]", out)
        dt = re.search(r"DragonDeathTime: (-?\d+)", out)
        ph = re.search(r"DragonPhase: (-?\d+)", out)
        hp = re.search(r"Health: ([-0-9.Ee]+)f", out)
        trace.append({"pos": pos.group(1) if pos else None, "death_time": int(dt.group(1)) if dt else None,
                      "phase": int(ph.group(1)) if ph else None, "health": hp.group(1) if hp else None})
    r.cmd("tick step 1"); time.sleep(0.12)
orbs = r.cmd("execute as @e[type=experience_orb,x=2000,y=100,z=2000,distance=..300] run data get entity @s")
total = 0
values = []
for part in orbs.split("has the following entity data")[1:]:
    v = re.search(r"Value: (-?\d+)", part)
    c = re.search(r"Count: (\d+)", part)
    if v:
        values.append((int(v.group(1)), int(c.group(1)) if c else 1))
        total += values[-1][0] * values[-1][1]
r.cmd("kill @e[type=experience_orb,x=2000,y=100,z=2000,distance=..300]")
r.cmd("tick unfreeze")
r.cmd("forceload remove 1984 1984 2016 2016")
json.dump({"before": first, "trace": trace, "xp_total": total, "orbs": values, "orbs_raw": orbs}, open(sys.argv[1], "w"), indent=1)
print("xp", total, "ticks", sum(1 for t in trace if t))
