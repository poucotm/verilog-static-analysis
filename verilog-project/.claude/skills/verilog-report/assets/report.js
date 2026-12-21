document.querySelectorAll('.sevfilter button').forEach(function(b){
  b.addEventListener('click',function(){
    var s=b.dataset.sev;
    document.querySelectorAll('.sevfilter button').forEach(function(x){x.classList.toggle('on',x===b);});
    document.querySelectorAll('table.summary tbody tr').forEach(function(r){
      r.hidden=(s!=='all'&&r.dataset.sev!==s);
    });
  });
});
