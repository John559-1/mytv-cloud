"""Standalone UI preview with imaginary endpoints; never a production feed."""
from pathlib import Path
import json, tempfile, shutil
import mytv
config=json.loads((mytv.ROOT/"config.json").read_text())
stamp=mytv.now()
names=[("央视","央视示例 1","reachable",128),("地方卫视","地方卫视示例","reachable",180),("港澳台","港澳台示例","restricted",None),("动漫","动漫示例","unchecked",None),("海外","海外示例 1","reachable",96),("海外","海外示例 2","failed",None),("电影电视剧","影视示例","unconfirmed",None)]
rows=[]
for i,(group,name,status,latency) in enumerate(names):
    rows.append({"name":name,"group":group,"source":"fixture-a" if i<4 else "fixture-b","url":f"https://example.invalid/{i}.m3u8","tvg_id":"","logo":"","state":status,"latency_ms":latency,"included":status!="failed"})
state={"updated_at":stamp,"channels":rows,"sources":{"fixture-a":{"state":"ok","channels":rows[:4],"last_success":stamp},"fixture-b":{"state":"stale","channels":rows[4:],"last_success":stamp}}}
with tempfile.TemporaryDirectory() as directory:
    folder=Path(directory);mytv.write_output(state,config,folder,demo=True)
    shutil.copyfile(folder/"index.html",mytv.ROOT.parent/"MyTV-Cloud-demo.html")
