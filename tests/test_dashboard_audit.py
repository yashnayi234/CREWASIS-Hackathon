"""Execute the real dashboard methods in Node with a small DOM/fetch harness.

These prove request/state/rendering behavior, not browser layout. No model calls,
server, database or project writes. Browser visual checks are a separate step.
"""

import json
from pathlib import Path
import shutil
import subprocess

import pytest

JS = Path(__file__).resolve().parent.parent / "web" / "app.js"
NODE = shutil.which("node")

HARNESS = r"""
const fs = require('fs');
const vm = require('vm');
const assert = require('assert').strict;
const scenario = process.argv[2];
let fetchImpl;
let buttons = [], panels = [];
const listeners = {};
const section = {innerHTML:'', addEventListener:(name,fn)=>{listeners[name]=fn}, contains:()=>true};
const doc = {
  getElementById: id => id === 'actionPlanSection' ? section : null,
  querySelectorAll: selector => selector === '[data-audit-button]' ? buttons : panels,
  addEventListener:()=>{},
};
const ctx = vm.createContext({document:doc, window:{addEventListener:()=>{}}, URL, AbortController,
  setTimeout, clearTimeout, console, fetch:(...args)=>fetchImpl(...args)});
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8')+'\nglobalThis.Dashboard = CrewasisDashboard;',ctx);
const app = Object.create(ctx.Dashboard.prototype);
Object.assign(app, {dom:{}, currentProject:'ridge-wallet', currentMode:'real', auditActive:null,
  auditViewVersion:0, recommendationsLoadVersion:0, auditCardTargets:new Map()});
const fp = 'a'.repeat(64);
function card(id='gen-002') {
  const classes = new Set();
  const panel={hidden:true, innerHTML:'', isConnected:true, attrs:{},
    setAttribute(k,v){this.attrs[k]=v},classList:{add:x=>classes.add(x),remove:x=>classes.delete(x)}};
  const b={dataset:{recommendationId:id},disabled:false,textContent:'Audit this recommendation',attrs:{},
    setAttribute(k,v){this.attrs[k]=v}, closest:selector=>({querySelector:()=>panel})};
  buttons=[b]; panels=[panel];
  app.auditCardTargets.set(id,{recommendation_id:id,audit_target_fingerprint:fp,project:'ridge-wallet',viewVersion:0});
  return {b,panel,classes};
}
function report(id='gen-002') {
  return {run_status:'completed',decision:'Test first',decision_explanation:'Outcome remains unmeasured.',run_id:'test-run',
    audit_target:{project:'ridge-wallet',fingerprint:fp,recommendation_index:Number(id.slice(4))},
    claims:[{claim_text:'Customers praise durability',status:'Partially supported',
      supporting_evidence:[{evidence_id:'e1',quote:'Durable construction',explanation:'A review observation.'}],
      contradicting_evidence:[],source_traceability_status:{status:'Missing original source URLs',records_with_original_urls:0,records_missing_original_urls:1},
      coverage_limitations:['One summarized review record.'],evidence_gaps:['Original review URLs']}],
    evidence_records:[{evidence_id:'e1',source_platform:'Review platform',source_url:null,source_date:null,capture_date:null,source_type:'review_summary',freshness:'unknown'}],
    source_traceability_summary:{total_audited_evidence_records:1,records_with_original_source_urls:0,records_missing_original_urls:1,
      unique_identifiable_sources:0,unknown_source_date_count:1,unknown_capture_date_count:1,stale_source_count:0,
      source_types_represented:['review_summary'],freshness_criterion:'Older than 90 days',counting_note:'Records, not individual reviews.'},
    evidence_gaps:['Original review URLs'],proposed_next_action:'Verify original reviews before a bounded test.'};
}
const response=(data,ok=true,status=200)=>({ok,status,json:async()=>data});
async function main() {
  if(scenario==='loading_success') {
    const {b,panel}=card(); let release; let sent;
    fetchImpl=(url,opts)=>{sent={url,opts};return new Promise(resolve=>{release=resolve})};
    const pending=app.auditRecommendation(b);
    assert(b.disabled); assert(!panel.hidden); assert(panel.innerHTML.includes('Auditing recommendation'));
    assert.equal(panel.attrs['aria-busy'],'true'); assert.equal(b.attrs['aria-expanded'],'true');
    assert.equal(sent.url,'/audits/recommendation?project=ridge-wallet');
    assert.equal(sent.opts.method,'POST');
    assert.deepEqual(JSON.parse(sent.opts.body),{recommendation_id:'gen-002',expected_fingerprint:fp});
    release(response(report())); await pending;
    assert(!b.disabled); assert.equal(panel.attrs['aria-busy'],'false'); assert.equal(app.auditActive,null);
    for(const text of ['Test first','Claim-by-claim audit','Supporting evidence','Contradicting evidence','Source Traceability Summary','Missing original source URL','Proposed next action']) assert(panel.innerHTML.includes(text),text);
    assert(!panel.innerHTML.includes('Auditing recommendation'));
  } else if(scenario==='unavailable') {
    const {b,panel,classes}=card();
    fetchImpl=async()=>response({detail:{code:'planner_unavailable',message:'Claude CLI is unavailable.'}},false,503);
    await app.auditRecommendation(b);
    assert(panel.innerHTML.includes('Claude CLI is unavailable.')); assert(panel.innerHTML.includes('Audit not completed'));
    assert(!panel.innerHTML.includes('Need more evidence')); assert(!panel.innerHTML.includes('audit-verdict'));
    assert(classes.has('audit-error')); assert(!b.disabled);
    fetchImpl=async()=>response(report()); await app.auditRecommendation(b);
    assert(!classes.has('audit-error')); assert(panel.innerHTML.includes('Test first'));
  } else if(scenario==='incomplete') {
    const {b,panel}=card(); const data=report(); data.run_status='incomplete';data.decision='Need more evidence';
    fetchImpl=async()=>response(data); await app.auditRecommendation(b);
    assert(panel.innerHTML.includes('Audit incomplete')); assert(!panel.innerHTML.includes('audit-verdict'));
    assert(!panel.innerHTML.includes('Need more evidence'));
  } else if(scenario==='completed_need_more') {
    const {b,panel}=card(); const data=report();data.decision='Need more evidence';
    fetchImpl=async()=>response(data); await app.auditRecommendation(b);
    assert(panel.innerHTML.includes('audit-verdict')); assert(panel.innerHTML.includes('Need more evidence'));
  } else if(['late_project','late_mode','late_refresh'].includes(scenario)) {
    const {b,panel}=card();let release;
    fetchImpl=()=>new Promise(resolve=>{release=resolve});const pending=app.auditRecommendation(b);
    if(scenario==='late_project') app.currentProject='magic-spoon';
    if(scenario==='late_mode') app.currentMode='mock';
    app.invalidateAuditDisplay();
    assert(panel.hidden); assert(b.disabled);
    release(response(report()));await pending;
    assert(panel.hidden);assert(!panel.innerHTML.includes('Test first'));assert.equal(app.auditActive,null);
  } else if(scenario==='wrong_target') {
    const {b,panel}=card();fetchImpl=async()=>response(report('gen-001'));await app.auditRecommendation(b);
    assert(panel.innerHTML.includes('does not match'));assert(!panel.innerHTML.includes('audit-verdict'));
  } else if(scenario==='escape_content') {
    const data=report();data.claims[0].claim_text='<img src=x onerror=alert(1)>';
    data.claims[0].supporting_evidence[0].quote='<script>bad()</script>';
    data.proposed_next_action='<svg onload=alert(1)>';
    data.evidence_records[0].source_url='javascript:alert(1)';
    const html=app.renderAuditReport(data);
    assert(!html.includes('<script>'));assert(!html.includes('<img'));assert(!html.includes('<svg'));
    assert(html.includes('&lt;img'));assert(html.includes('Missing original source URL'));assert(!html.includes('javascript:'));
    data.evidence_records[0].source_url='https://example.test/review/1';
    const linked=app.renderAuditReport(data);assert(linked.includes('rel="noopener noreferrer"'));assert(linked.includes('https://example.test/review/1'));
  } else if(scenario==='sorted_cards') {
    const recs=[{recommendation_id:'gen-002',action:'Rank one',audit_target_fingerprint:fp},
      {recommendation_id:'gen-001',action:'Rank two',audit_target_fingerprint:'b'.repeat(64)}];
    fetchImpl=async()=>response({generated:true,recommendations:recs});await app.loadRecommendations();
    assert(section.innerHTML.indexOf('data-recommendation-id="gen-002"')<section.innerHTML.indexOf('data-recommendation-id="gen-001"'));
    assert.equal(app.auditCardTargets.get('gen-002').action,'Rank one');
    assert.equal(app.auditCardTargets.get('gen-001').audit_target_fingerprint,'b'.repeat(64));
    app.currentMode='mock';await app.loadRecommendations();assert(!section.innerHTML.includes('data-audit-button'));
    app.currentMode='real';app.currentProject='magic-spoon';await app.loadRecommendations();assert(!section.innerHTML.includes('data-audit-button'));
  } else if(scenario==='late_cards') {
    let release;fetchImpl=()=>new Promise(resolve=>{release=resolve});const pending=app.loadRecommendations();
    app.currentProject='magic-spoon';app.invalidateAuditDisplay();section.innerHTML='New project content';
    release(response({generated:true,recommendations:[{recommendation_id:'gen-001',audit_target_fingerprint:fp,action:'Old ridge card'}]}));
    await pending;assert.equal(section.innerHTML,'New project content');assert.equal(app.auditCardTargets.size,0);
  } else if(scenario==='duplicate_click') {
    const {b}=card();let release,calls=0;fetchImpl=()=>{calls++;return new Promise(resolve=>{release=resolve})};
    const pending=app.auditRecommendation(b);await app.auditRecommendation(b);assert.equal(calls,1);
    release(response(report()));await pending;
  } else if(scenario==='delegated_click') {
    const {b,panel}=card();fetchImpl=async()=>response(report());app.setupEventListeners();
    listeners.click({target:{closest:()=>b}});await new Promise(resolve=>setImmediate(resolve));
    assert(panel.innerHTML.includes('Test first'));
  } else if(scenario==='network_error') {
    const {b,panel}=card();fetchImpl=async()=>{throw new Error('Network connection failed')};
    await app.auditRecommendation(b);assert(panel.innerHTML.includes('Network connection failed'));assert(!b.disabled);
    assert.equal(app.auditActive,null);assert.equal(panel.attrs['aria-busy'],'false');
  } else { throw Error('Unknown test scenario'); }
  console.log(JSON.stringify({scenario,ok:true}));
}
main().catch(error=>{console.error(error.stack);process.exitCode=1});
"""


@pytest.mark.skipif(NODE is None, reason="Node is required for dashboard behavior tests")
@pytest.mark.parametrize("scenario", [
    "loading_success", "unavailable", "incomplete", "completed_need_more",
    "late_project", "late_mode", "late_refresh", "wrong_target", "escape_content",
    "sorted_cards", "late_cards", "duplicate_click", "delegated_click", "network_error",
])
def test_dashboard_audit_behavior(scenario):
    proc = subprocess.run([NODE, "-e", HARNESS, str(JS), scenario], capture_output=True,
                          text=True, encoding="utf-8", timeout=15, check=False)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert json.loads(proc.stdout)["ok"] is True
