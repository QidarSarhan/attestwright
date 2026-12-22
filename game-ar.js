(function gameClient(cfg) {
  const $ = id => document.getElementById(id);
  const play = $('play'), pause = $('pause'), board = $('board'), form = $('round');
  let index = 0, correct = 0, remaining = 0, started = 0, timer = 0, manual = false, active = false;
  const display = () => { $('time').textContent = Math.ceil(remaining/1000); };
  function halt() {
    clearInterval(timer);
    timer = 0;
    if (started) remaining = Math.max(0,remaining-(performance.now()-started));
    started = 0;
    display();
  }
  function finish(expired) {
    halt();
    active = false;
    board.hidden = true;
    pause.hidden = true;
    play.hidden = false;
    play.textContent = cfg.replay;
    $('feedback').textContent = [expired ? cfg.expired : '',correct>=4 ? cfg.win : cfg.loss,correct+'/'+cfg.rounds.length,
      cfg.unresolved+' '+(cfg.rounds.length-index)].filter(Boolean).join(' · ');
    if (board.contains(document.activeElement) || document.activeElement === pause || document.activeElement === document.body) play.focus();
  }
  function tick() {
    const left = Math.max(0,remaining-(performance.now()-started));
    $('time').textContent = Math.ceil(left/1000);
    if (!left) finish(true);
  }
  function resume() {
    if (!active || manual || document.hidden || timer) return;
    if (remaining <= 0) { finish(true); return; }
    started = performance.now();
    timer = setInterval(tick,150);
  }
  function load(focus) {
    $('game-form').reset();
    $('progress').textContent = (index+1)+' / '+cfg.rounds.length;
    if (cfg.proof) {
      const round = cfg.rounds[index];
      $('strip').textContent = round.id+' · '+round.digest;
      for (const [id, values] of [['summary',round.summaries],['artifact',round.artifacts]]) {
        Array.from($(id).options).slice(1).forEach((option,i)=>{ option.textContent = values[i]; });
      }
      if (focus) $('summary').focus();
    } else {
      cfg.rounds[index].forEach((row,side)=>row.forEach((value,i)=>{ $('value-'+side+'-'+i).textContent = value; }));
      if (focus) form.querySelector('input').focus();
    }
  }
  function submit(choice) {
    if (!active || manual || !timer) return;
    if (performance.now()-started >= remaining) { finish(true); return; }
    const round = cfg.rounds[index];
    const answer = cfg.proof ? round.answer : round[0].findIndex((v,i)=>v!==round[1][i]);
    const right = answer === choice;
    board.dataset.result = right ? "correct" : "incorrect";
    if (right) correct++;
    const feedback = (right?cfg.correct:cfg.incorrect)+' · '+(cfg.proof ? (answer==='aside'?cfg.noPair:cfg.match) : cfg.fields[answer===-1?4:answer]);
    index++;
    if (index===cfg.rounds.length) {
      finish(false);
      $('feedback').textContent = feedback+' · '+$('feedback').textContent;
    } else {
      load(true);
      $('feedback').textContent = feedback;
    }
  }
  play.addEventListener('click',()=>{
    index = correct = 0;
    delete board.dataset.result;
    remaining = cfg.seconds*1000;
    manual = false;
    active = true;
    play.hidden = true;
    pause.hidden = false;
    pause.textContent = cfg.pause;
    board.hidden = false;
    form.disabled = false;
    $('feedback').textContent = '';
    display();
    load(true);
    resume();
  });
  pause.addEventListener('click',()=>{
    manual = !manual;
    form.disabled = manual;
    pause.textContent = manual ? cfg.resume : cfg.pause;
    if (manual) halt(); else resume();
  });
  form.addEventListener('keydown',event=>{
    if (event.key==='Enter' && event.target.matches('input[type=radio]')) {
      event.preventDefault();
      $('submit').click();
    }
  });
  $('game-form').addEventListener('submit',event=>{
    event.preventDefault();
    if (cfg.proof) {
      if ($('summary').value && $('artifact').value) submit($('summary').value+$('artifact').value);
      else $('feedback').textContent = cfg.choose;
    } else {
      const selected = form.querySelector('input:checked');
      if (selected) submit(Number(selected.value));
      else $('feedback').textContent = cfg.choose;
    }
  });
  if (cfg.proof) $('aside').addEventListener('click',()=>submit('aside'));
  document.addEventListener('visibilitychange',()=>{ if (document.hidden) halt(); else resume(); });
  play.hidden = false;
})({"proof":true,"fields":["المسار","الحجم","البصمة","الأذونات","كل الحقول متطابقة"],"rounds":[{"answer":"11","id":"C-01","digest":"4bc1","summaries":["C-01 · 4bc1","C-01 · 8fa2"],"artifacts":["C-01 · 4bc1","C-00 · 4bc1"]},{"answer":"21","id":"C-02","digest":"110e","summaries":["C-02 · 8fa2","C-02 · 110e"],"artifacts":["C-02 · 110e","C-00 · 110e"]},{"answer":"aside","id":"C-03","digest":"c66b","summaries":["C-03 · c66b","C-03 · 8fa2"],"artifacts":["C-03 · 36fa","C-00 · c66b"]},{"answer":"12","id":"C-04","digest":"7b91","summaries":["C-04 · 7b91","C-04 · 8fa2"],"artifacts":["C-00 · 7b91","C-04 · 7b91"]},{"answer":"22","id":"C-05","digest":"aba8","summaries":["C-05 · 8fa2","C-05 · aba8"],"artifacts":["C-00 · aba8","C-05 · aba8"]},{"answer":"aside","id":"C-06","digest":"223a","summaries":["C-06 · 223a","C-06 · 8fa2"],"artifacts":["C-06 · 36fa","C-00 · 223a"]}],"seconds":72,"replay":"العب مجددًا","pause":"إيقاف مؤقت","resume":"متابعة","expired":"انتهى الوقت","win":"اكتملت مراجعة البطاقات","loss":"المراجعة غير مكتملة","unresolved":"دون حسم","correct":"إجابة صحيحة","incorrect":"إجابة غير صحيحة","choose":"اختر إجابة للمتابعة.","match":"كانت هناك بطاقة وملف متطابقان.","noPair":"لا تطابق هذه البطاقة أي زوج."});
