/* "So what?" cards: rigs, price vs. breakeven, DUC inventory.
   Every figure is computed from window.PERMIAN (data.js), so the text follows each refresh. */
(function(){
  var box=document.getElementById('sw'), P=window.PERMIAN;
  if(!box||!P)return;
  // Breakeven and watch thresholds come from intelligence_config.json (via intelligence.js), so the cards,
  // the KPI margin and the Energy Intelligence alerts all use the same values. Fallbacks only if it is missing.
  var IC=(window.PERMIAN_INTEL&&window.PERMIAN_INTEL.config)||{}, RULES={};
  ((window.PERMIAN_INTEL&&window.PERMIAN_INTEL.alerts)||[]).forEach(function(a){RULES[a.id]=a.rule;});
  function thr(id,def){return RULES[id]?RULES[id].value:def;}
  var BE=IC.breakeven?{value:IC.breakeven.value,label:IC.breakeven.label}:{value:67,label:'Dallas Fed Energy Survey, Q1 2026'};
  var T={rigRun:thr('rigs_decline_run',3),margin:thr('wti_margin_thin',10),cover:thr('duc_cover_low',1.5),draws:thr('duc_draw_run',3)};
  window.BREAKEVEN=BE;   // shared with index.html (margin KPI, chart line, intelligence)
  var rows=P.rows, end=rows.map(function(r){return r.period;}).indexOf(P.updated);
  if(end<12)return;
  var cur=rows[end], prevM=rows[end-1], prevY=rows[end-12], month=P.updated.slice(0,7);

  function n(v,d){return Number(v).toLocaleString('en-US',{minimumFractionDigits:d||0,maximumFractionDigits:d||0});}
  function sg(v,d){return (v>0?'+':'')+n(v,d);}
  function pc(a,b){return sg((a/b-1)*100,1)+'%';}
  // consecutive monthly moves in one direction (+1 up, -1 down), ending at the latest actual
  function streak(k,dir){var c=0;for(var i=end;i>0&&(rows[i][k]-rows[i-1][k])*dir>0;i--)c++;return c;}
  function corr(a,b){var m=a.length,ma=0,mb=0,s=0,va=0,vb=0,i;for(i=0;i<m;i++){ma+=a[i]/m;mb+=b[i]/m;}
    for(i=0;i<m;i++){s+=(a[i]-ma)*(b[i]-mb);va+=Math.pow(a[i]-ma,2);vb+=Math.pow(b[i]-mb,2);}return s/Math.sqrt(va*vb);}
  function yy(k,i){return (i<12||rows[i][k]==null||rows[i-12][k]==null)?null:rows[i][k]/rows[i-12][k]-1;}
  function bestLag(since){var best=null,all=[];for(var L=0;L<=12;L++){var a=[],b=[];for(var i=12;i<=end;i++){
      if(rows[i].period<since||i-L<12)continue;var x=yy('active_rigs',i-L),y=yy('crude_oil_prod',i);if(x!=null&&y!=null){a.push(x);b.push(y);}}
    if(a.length>24){var r=corr(a,b);all.push({lag:L,r:r});if(!best||r>best.r)best={lag:L,r:r};}}
    if(best){var near=all.filter(function(o){return best.r-o.r<=0.02;}).map(function(o){return o.lag;});best.lo=Math.min.apply(null,near);best.hi=Math.max.apply(null,near);}return best;}

  function card(title,f){
    var keys=['Measure','Source and status','Change','Hypothesis','Knock-on effect','Decision it informs','What would change my view'];
    return '<article class="sw"><h3>'+title+'</h3><dl>'+keys.map(function(k,i){return '<dt>'+k+'</dt><dd>'+f[i]+'</dd>';}).join('')+'</dl></article>';
  }
  var actual='EIA STEO, actual through '+month+'.';

  // 1. rigs
  var lag=bestLag('2022-01-01'), down=streak('active_rigs',-1);
  var rigs=card('Active rigs',[
    'Average number of rigs drilling in the Permian during the month.',
    actual,
    n(cur.active_rigs)+' rigs: '+sg(cur.active_rigs-prevM.active_rigs)+' vs. prior month, '+pc(cur.active_rigs,prevY.active_rigs)+' vs. a year earlier. Crude: '+pc(cur.crude_oil_prod,prevY.crude_oil_prod)+' over the same year.',
    'Rig changes reach output with a delay, because wells must be drilled and then completed.'+(lag?' Since 2022, year-on-year rig changes line up best with crude changes '+lag.lag+' months later (r = '+lag.r.toFixed(2)+')'+(lag.hi>lag.lo?'; lags of '+lag.lo+' to '+lag.hi+' months are nearly as strong':'')+'. This is a correlation on overlapping periods, not proof of cause.':''),
    'More rigs add to wells drilled first, then to completions or to the uncompleted inventory.',
    'A service company can test its crew and equipment plan for the coming months against this trend.',
    T.rigRun+' monthly declines in a row. Current run of declines: '+down+'.'
  ]);

  // 2. price vs breakeven
  var gap=cur.wti-BE.value, fc=rows.slice(end+1).filter(function(r){return r.wti!=null;}), f6=fc[Math.min(5,fc.length-1)];
  var price=card('WTI price vs. breakeven',[
    'Monthly WTI spot price minus the price operators say they need to drill a new Permian well profitably.',
    actual+' Breakeven $'+BE.value+' is a survey average ('+BE.label+'); individual firms differ.',
    'WTI $'+n(cur.wti,2)+', '+(gap>=0?'$'+n(gap,2)+' above':'$'+n(-gap,2)+' below')+' breakeven. A year earlier WTI was $'+n(prevY.wti,2)+'.',
    gap>=0?'The margin supports drilling, but costs, hedges, budgets and takeaway capacity can hold activity back.':'New drilling is under pressure for the average respondent.',
    'A sustained change in margin tends to show in the rig count before it shows in production.',
    'Whether to plan around expanding, flat or shrinking drilling activity.',
    'WTI within $'+T.margin+' of breakeven (below $'+(BE.value+T.margin)+').'+(f6?' EIA forecast for '+f6.period.slice(0,7)+': $'+n(f6.wti,0)+' (a forecast, not a measurement).':'')
  ]);

  // 3. DUCs
  var gapW=cur.new_wells_drilled-cur.new_wells_completed, cover=cur.ducs/cur.new_wells_completed,
      ups=streak('ducs',1), dns=streak('ducs',-1);
  var duc=card('DUC inventory',[
    'Wells drilled but not yet completed.',
    actual,
    n(cur.ducs)+' wells: '+sg(cur.ducs-prevM.ducs)+' vs. prior month, '+pc(cur.ducs,prevY.ducs)+' vs. a year earlier. '+(ups?'Up '+ups+' month(s) in a row.':dns?'Down '+dns+' month(s) in a row.':'Flat in the latest month.'),
    'A thinner buffer leaves less room to raise completions without drilling more. The data alone does not show why operators built or drew it.',
    'Latest month: '+n(cur.new_wells_drilled)+' drilled, '+n(cur.new_wells_completed)+' completed ('+sg(gapW)+'). The inventory equals about '+cover.toFixed(1)+' months of completions.',
    'How much near-term supply can come from completion crews alone, compared with new drilling.',
    'Cover below '+T.cover+' months, or '+T.draws+' monthly draws in a row. Current run of draws: '+dns+'.'
  ]);

  box.innerHTML=rigs+price+duc;
})();
