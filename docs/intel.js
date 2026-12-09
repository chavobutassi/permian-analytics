/* Energy Intelligence — renders window.PERMIAN_INTEL (docs/intelligence.js, written by intelligence.py).
   Nothing is computed here: every sentence, threshold and status comes from the Python module, so the
   page and the JSON in data/processed/intelligence.json always say the same thing. */
(function(){
  var box=document.getElementById('intel'); if(!box)return;
  var I=window.PERMIAN_INTEL, P=window.PERMIAN||{};
  var st=document.getElementById('intel-status'), al=document.getElementById('intel-alerts'), gr=document.getElementById('intel-guard');
  if(!I){box.innerHTML='<p class="intel-note">intelligence.js not found — run <code>python intelligence.py</code>.</p>';return;}

  function esc(s){return String(s==null?'':s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
  function n(v,d){if(v==null||isNaN(v))return '—';var a=Math.abs(v),dd=d!=null?d:(a>=100?0:(a>=10?1:2));return Number(v).toLocaleString('en-US',{minimumFractionDigits:dd,maximumFractionDigits:dd});}
  function sg(v,d){return v==null?'—':(v>0?'+':(v<0?'−':''))+n(Math.abs(v),d);}

  // Evidence line: series · period = value vs. reference period = value → result
  function evi(e){
    var s='<span class="ev-s">'+esc(e.series)+'</span> '+esc(e.period||'');
    if(e.value!=null)s+=' = '+n(e.value)+(e.unit&&e.stat!=='revision'?' '+esc(e.unit):'');
    if(e.ref_period){s+=' vs. '+esc(e.ref_period)+(e.ref_value!=null?' = '+n(e.ref_value):'');}
    if(e.result!=null){
      var u=e.result_unit, r=u==='%'?sg(e.result,1)+'%':(u==='z'?'z '+sg(e.result,2):(u==='percentile'?n(e.result,0)+'th pct':(u==='months'?n(Math.abs(e.result),0)+' mo run':sg(e.result)+(u&&u!=='abs'?' '+esc(u):'')))));
      s+=' → '+r;
    }
    return '<span class="ev">'+s+'</span>';
  }
  var KIND={arithmetic:'Arithmetic',association:'Association',data_caveat:'Data caveat'};
  function li(x){
    var tag='<span class="tp">'+esc(x.topic_label)+'</span>';
    if(KIND[x.kind])tag+='<span class="kd '+x.kind+'">'+KIND[x.kind]+'</span>';
    if(x.status)tag+='<span class="st '+(x.status==='triggered'?'hit':'near')+'">'+(x.status==='triggered'?'TRIGGERED':'NEAR')+'</span>';
    var ev=(x.evidence||[]).length?'<details class="evd"><summary>Evidence ('+x.evidence.length+')</summary>'+x.evidence.map(evi).join('')+'</details>':'';
    return '<li><div class="tags">'+tag+'</div>'+x.text+ev+'</li>';
  }
  function col(cls,t,sub,a){return '<div class="ib '+cls+'"><h3>'+t+'</h3><p class="ib-sub">'+sub+'</p><ul>'+a.map(li).join('')+'</ul></div>';}

  // Freshness: the intelligence must have been built from the data now on the page.
  var fpData=(P.meta||{}).data_fingerprint, stale=fpData&&I.data_fingerprint&&fpData!==I.data_fingerprint;
  var s=I.summary.alerts;
  if(st)st.innerHTML=(stale?'<span class="stale">Built from a different data version than the charts (data '+esc(fpData)+', intelligence '+esc(I.data_fingerprint)+'). Re-run intelligence.py.</span> ':'')+
    'Actual data through <b>'+esc(I.last_actual)+'</b> · history from '+esc(I.history_from)+' · data version <span class="mono">'+esc(I.data_fingerprint)+'</span> · '+
    '<b class="c-hit">'+s.triggered+' triggered</b> · <b class="c-near">'+s.near+' near</b> · '+s.clear+' clear of '+I.alerts.length+' rules';

  box.innerHTML=
    col('show','What the data shows','Measured changes in actual months: levels, m/m and y/y moves, runs, historical extremes and unusual moves.',I.shows)+
    col('mean','What it could mean','Arithmetic identities between series, associations labelled as such, and readings the data can test. No assigned causes.',I.means)+
    col('watch','What to watch','Rules triggered or close to their threshold, with how often each held in history, plus EIA revisions.',I.watch);

  // Alert rules table
  if(al){
    var showAll=false;
    function draw(){
      var rows=I.alerts.filter(function(a){return showAll||a.status==='triggered'||a.status==='near';});
      var sevCls={alert:'sev-a',watch:'sev-w',info:'sev-i'};
      var stCls={triggered:'hit',near:'near',clear:'ok',unavailable:'na'};
      al.querySelector('tbody').innerHTML=rows.map(function(a){
        var h=a.history||{}, u=a.unit, v=a.value;
        var now=v==null?'—':(u==='%'?sg(v,1)+'%':(u==='z'?'z '+sg(v,2):(u==='percentile'?Math.floor(v)+'th':(a.rule.type==='streak'?n(v,0)+' mo':n(v)+' '+esc(u)))));
        var hist=h.months_evaluable?(h.months_met+' / '+h.months_evaluable+' mo ('+n(h.rate_pct,1)+'%)'+(h.last_before?'<span class="d">last before now: '+esc(h.last_before)+'</span>':(h.current_run?'<span class="d">current run '+h.current_run+' mo</span>':''))):'—';
        return '<tr><td><span class="st '+stCls[a.status]+'">'+a.status.toUpperCase()+'</span></td>'+
          '<td><span class="sev '+(sevCls[a.severity]||'')+'">'+esc(a.severity)+'</span></td>'+
          '<td>'+esc(a.topic_label)+'</td><td><b>'+esc(a.name)+'</b><span class="d">'+esc(a.condition)+'</span></td>'+
          '<td class="mono">'+now+'</td><td class="mono">'+hist+'</td></tr>';
      }).join('')||'<tr><td colspan="6">No rule is triggered or near its threshold.</td></tr>';
      var b=document.getElementById('intel-all'); if(b)b.textContent=showAll?'Show active only':'Show all '+I.alerts.length+' rules';
    }
    var b=document.getElementById('intel-all'); if(b)b.onclick=function(){showAll=!showAll;draw();};
    draw();
  }
  if(gr)gr.innerHTML=(I.guardrails||[]).map(function(g){return '<li>'+esc(g)+'</li>';}).join('');
})();
