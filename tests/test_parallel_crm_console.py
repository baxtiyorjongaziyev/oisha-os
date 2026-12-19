"""Run the actual CRM scripts in page order with a synthetic DOM and no network."""
from pathlib import Path
import shutil
import subprocess

import pytest


SCRIPT = r"""
const assert = require("node:assert/strict"), fs = require("node:fs"), vm = require("node:vm");
const html = fs.readFileSync("parallel_crm.html", "utf8");
function element() {
    return {value:"", parentElement:{}, children:[], addEventListener(){}, setAttribute(){},
            append(...args){this.children.push(...args)}, replaceChildren(...args){this.children=args}};
}
const nodes = new Map([...html.matchAll(/\bid="([^"]+)"/g)].map(m=>[m[1],element()]));
const document = {getElementById:id=>nodes.get(id), createElement:element};
let poll, requests = 0, state = "unavailable";
const context = vm.createContext({
    document, clearTimeout, Option:function(){}, setInterval:fn=>{poll=fn},
    fetch: async path => {
        assert.ok(path.startsWith("/api/crm/parallel/snapshot?"));
        requests++;
        const now = Math.floor(Date.now()/1000);
        return {ok:true, json:async()=>({
            enabled:true, writeback:true, leads_fresh:true, leads_checked_at:now,
            sync:{state,checked_at:now}, pipelines:[], operations:[], users:[],
            sales_assignment_gaps:0, sales_unmapped:1,
            leads:[{id:1, name:"Synthetic", status_id:2, pipeline_id:3, seller:"Synthetic",
                    assignment_status:path.includes("sales_access=true")?"unmapped":"absent"}],
            loaded_total:1, limit:200
        })};
    }
});
for (const [,file] of html.matchAll(/<script src="\/api\/crm\/parallel\/assets\/([\w.]+)"/g)) {
    vm.runInContext(fs.readFileSync(file,"utf8"),context,{filename:file});
}
setImmediate(()=>{
    assert.equal(requests,1);
    assert.equal(nodes.get("error").textContent,"");
    assert.equal(nodes.get("board").children[0].children[1].className,"lead-card");
    assert.equal(nodes.get("sales-gaps").hidden,false);
    const label=()=>nodes.get("board").children[0].children[1].children[2].children[0].textContent;
    assert.equal(label(),"Sotuvchi belgilanmagan");
    assert.equal(nodes.get("notice").className,"warn");
    assert.match(nodes.get("notice").textContent,/Sinxronlash tugamadi/);
    assert.equal(vm.runInContext("typeof reasons.quiet_hours_deferred",context),"string");
    assert.equal(vm.runInContext("typeof reasons.remote_read_unavailable",context),"string");
    state="ready";
    poll();
    setImmediate(()=>{
        assert.equal(requests,2);
        assert.equal(nodes.get("error").textContent,"");
        assert.equal(nodes.get("notice").className,"");
        nodes.get("sales-gaps").onclick();
        setImmediate(()=>{
            assert.equal(requests,3);
            assert.equal(nodes.get("error").textContent,"");
            assert.match(label(),/Faol akkauntga mosligi tasdiqlanmadi/);
            assert.equal(nodes.get("seller").disabled,true);
        });
    });
});
"""


def test_console_boots_and_recovers_without_reloading():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node runtime unavailable")
    templates = Path(__file__).resolve().parents[1] / "src" / "api" / "templates"
    subprocess.run([node, "-"], input=SCRIPT, text=True, cwd=templates, timeout=10, check=True)
