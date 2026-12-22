/* Phones: each section starts folded and opens from its title, so long pages can be scanned.
   The summary section of a page stays open. Wider screens are not touched. */
(function(){
  if(!window.matchMedia||!matchMedia('(max-width:640px)').matches)return;
  var KEEP=['overview','snapshot','glance','summary'];
  function set(sec,open){
    sec.classList.toggle('folded',!open);
    sec.querySelector('.fold-btn').setAttribute('aria-expanded',String(open));
    if(!open)return;
    /* charts and maps drawn or redrawn while hidden need their real width */
    if(window.Plotly)[].forEach.call(sec.querySelectorAll('.js-plotly-plot'),function(c){window.Plotly.Plots.resize(c);});
    window.dispatchEvent(new Event('resize'));
  }
  function reveal(hash){
    var t=hash&&hash.length>1&&document.getElementById(hash.slice(1));
    var sec=t&&t.closest('.blk.folded');
    if(sec){set(sec,true);t.scrollIntoView();}
  }
  [].forEach.call(document.querySelectorAll('section.blk'),function(sec){
    var head=sec.querySelector('.sec-h'),h2=head&&head.querySelector('h2');
    if(!h2)return;
    var b=document.createElement('button');
    b.type='button';b.className='fold-btn';
    while(h2.firstChild)b.appendChild(h2.firstChild);
    h2.appendChild(b);
    head.classList.add('fold-h');
    head.addEventListener('click',function(){set(sec,sec.classList.contains('folded'));});
    set(sec,KEEP.indexOf(sec.id)>=0);
  });
  document.addEventListener('click',function(e){
    var a=e.target.closest&&e.target.closest('a[href^="#"]');
    if(a)reveal(a.getAttribute('href'));
  });
  window.addEventListener('hashchange',function(){reveal(location.hash);});
  reveal(location.hash);
})();
