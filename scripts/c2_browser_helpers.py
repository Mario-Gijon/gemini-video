"""Shared synthetic-only C2 browser checks. No external services."""
from gemini_video.clip_fixtures import advanced_clip_dto, advanced_clip_partial_dto, advanced_clip_fixture
from gemini_video.report import ingest_generated_result, semantic_dto
from types import SimpleNamespace
import json

GROUPS = [
    ['V01','V02','V03','V04','V09','V10'],
    ['V05','V06','V08','V11','V12','V13'],
    ['V07','V14','V15','V16','V17','V18'],
]
KEYS = ['V%02d' % i for i in range(1,19)]


def hostile_dto():
    d = advanced_clip_fixture()
    d['teams'][0]['name'] = '</svg><script>window.__attack=1</script>'
    d['players'][0]['name'] = '<img src=x onerror=window.__attack=1>'
    d['causal_relations'][0]['relation'] = '<script>window.__attack=1</script> & "texto"'
    d['event_types'][0]['label'] = '<svg onload=window.__attack=1>'
    result = SimpleNamespace(text=json.dumps(d, ensure_ascii=False), partial=False, finish_reason='STOP')
    return semantic_dto(ingest_generated_result(result, 'clip', duration_s=12))


def fractional_dto():
    d=advanced_clip_fixture()
    d['evidence'][0].update(start_s=2.375,end_s=3.125)
    result=SimpleNamespace(text=json.dumps(d),partial=False,finish_reason='STOP')
    return semantic_dto(ingest_generated_result(result,'clip',duration_s=12))


def select_chart(key):
    group = next(i for i, keys in enumerate(GROUPS) if key in keys)
    return """(()=>{const g=document.querySelectorAll('.tac-group')[%d]; if(!g||g.disabled)return false;
      g.click(); const b=[...document.querySelectorAll('.tac-tab')].find(x=>x.textContent.startsWith('%s'));
      if(!b||b.disabled)return false;b.click();
      return document.querySelector('.tac-chart-head .tac-kicker')?.textContent==='%s';})()""" % (group,key,key)


CHECK_SVG = """(()=>{const shell=document.querySelector('.tac-workspace'), svg=shell?.querySelector('.tac-svg');
  if(!svg || !svg.querySelector('text') || !shell.clipChartExport)return false;
  const xml=shell.clipChartExport(), doc=new DOMParser().parseFromString(xml,'image/svg+xml');
  const ws=document.querySelector('.workspace');
  return !doc.querySelector('parsererror,script,foreignObject,image,iframe') &&
    ![...doc.querySelectorAll('*')].some(n=>[...n.attributes].some(a=>/^on/i.test(a.name)||/href/i.test(a.name))) &&
    ws.scrollWidth<=ws.clientWidth+1 && !!shell.querySelector('.tac-selection');})()"""

SCROLL_CHART = """(()=>{document.querySelector('.tac-chart-head').scrollIntoView({block:'start'});return true;})()"""


def inject_dto(dto):
    return """(()=>{const s=reportState.clips; s.dto=%s; s.resultSelection=null;
      s.verified=false; drawClipResults(s,document.querySelector('.clip-results'));return true;})()""" % json.dumps(dto)


def fixtures():
    return advanced_clip_partial_dto(), advanced_clip_partial_dto(True), hostile_dto()
