/* Visit measurement (PostHog). No cookies or local storage, no session recording,
   no click autocapture. Runs only on the published site and honours Do Not Track. */
(function(){
  if(location.hostname!=='chavobutassi.github.io')return;
  if(navigator.doNotTrack==='1')return;
  var ph=window.posthog=window.posthog||[];
  if(ph.__SV)return;
  ph.__SV=1;
  ph._i=[['phc_qXSfeA6gDY94hrVT5Cimq6jPRN6JyBrh2ehJWqkjYYcD',{
    api_host:'https://us.i.posthog.com',
    persistence:'memory',
    person_profiles:'identified_only',
    autocapture:false,
    capture_pageview:true,
    capture_pageleave:true,
    capture_performance:false,
    capture_dead_clicks:false,
    capture_exceptions:false,
    capture_heatmaps:false,
    disable_session_recording:true,
    disable_surveys:true,
    advanced_disable_flags:true,
    respect_dnt:true,
    loaded:function(p){
      // one extra signal: did the reader reach the "So what?" cards?
      var el=document.getElementById('sw');
      if(!el||!window.IntersectionObserver)return;
      var io=new IntersectionObserver(function(es){
        if(es.some(function(e){return e.isIntersecting;})){p.capture('sowhat_viewed');io.disconnect();}
      });
      io.observe(el);
    }
  },'posthog']];
  var s=document.createElement('script');
  s.async=true;s.crossOrigin='anonymous';s.src='https://us-assets.i.posthog.com/static/array.js';
  document.head.appendChild(s);
})();
