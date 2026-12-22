/* "Signals at a glance": one row per variable, read from the alert rules in intelligence.js.
   Nothing is computed here, so it cannot disagree with the Energy Intelligence table below.
   Rules of severity "info" are listed but never change a variable's status. */
(function(){
  var box=document.getElementById('signals'), I=window.PERMIAN_INTEL, P=window.PERMIAN;
  if(!box||!I||!I.alerts)return;
  var TOPICS=[
    ['production','Production','Transport and supply planning'],
    ['drilling','Drilling activity','Crew and equipment plan'],
    ['price','WTI price','Expanding, flat or shrinking activity'],
    ['duc','DUC inventory','Supply available from completions alone'],
    ['decline','Base decline','Drilling needed to hold output'],
    ['productivity','Productivity','Output expected per rig']
  ];
  function esc(s){return String(s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
  var rows=TOPICS.map(function(t){
    var rules=I.alerts.filter(function(a){return a.topic===t[0];});
    if(!rules.length)return '';
    var on=rules.filter(function(a){return a.status==='triggered'||a.status==='near';});
    var real=on.filter(function(a){return a.severity!=='info';});
    var st=real.some(function(a){return a.status==='triggered';})?['hit','Triggered']:
           real.length?['near','Near']:
           rules.every(function(a){return a.status==='unavailable';})?['na','No data']:['ok','Clear'];
    var why=on.length?on.map(function(a){return esc(a.name)+' <span class="sg-k">('+(a.status==='near'?'near':'triggered')+(a.severity==='info'?', info':'')+')</span>';}).join('<br>'):'No rule triggered or near its threshold.';
    return '<li><div class="sg-h"><h3>'+t[1]+'</h3><span class="st '+st[0]+'">'+st[1]+'</span></div><p>'+why+'</p><p class="sg-d">Informs: '+t[2]+'</p></li>';
  }).join('');
  var stale=P&&P.meta&&P.meta.last_attempt_outcome==='failed';
  if(stale){var d=document.querySelector('.site-hd .dot');if(d)d.classList.add('failed');}
  box.innerHTML='<h2 id="sg-t">Signals at a glance</h2><p class="sg-s">Alert rules on actual data through '+esc(String(I.last_actual).slice(0,7))+'. “Triggered” means a threshold was crossed; it is not a good or bad verdict.'+
    (stale?' <b class="sg-w">The last data check failed; the figures are from the previous successful refresh.</b>':'')+
    '</p><ul>'+rows+'</ul><p class="sg-s"><a href="#intelligence">All rules, thresholds and history</a></p>';
})();
