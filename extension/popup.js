// popup.js

const MAIL_SYSTEM_BASE = 'http://localhost:8000';
const MAIL_SYSTEM_URL = `${MAIL_SYSTEM_BASE}/api/mails`;
const PERSON_SYSTEM_URL = `${MAIL_SYSTEM_BASE}/api/persons`;

let personCache = [];

// 위치 입력방식(건물/호수 ↔ 소속단체) 토글
function updateLocVisibility() {
  const isAddr = document.querySelector('input[name="locMode"]:checked').value === 'addr';
  document.getElementById('group-building').style.display = isAddr ? '' : 'none';
  document.getElementById('group-unit').style.display = isAddr ? '' : 'none';
  document.getElementById('group-building-custom').style.display =
    (isAddr && document.getElementById('building').value === '__custom__') ? '' : 'none';
  document.getElementById('group-org').style.display = isAddr ? 'none' : '';
}

document.querySelectorAll('input[name="locMode"]').forEach(radio => {
  radio.addEventListener('change', updateLocVisibility);
});

// 건물 선택 "기타(직접입력)" 토글
document.getElementById('building').addEventListener('change', e => {
  document.getElementById('group-building-custom').style.display =
    e.target.value === '__custom__' ? '' : 'none';
});

function setStatus(text, kind) {
  const el = document.getElementById('status');
  el.textContent = text;
  el.className = kind || '';
}

// 현재 폼에서 위치 값을 읽어온다: { building, unit, org }
function readLocation() {
  const locMode = document.querySelector('input[name="locMode"]:checked').value;
  if (locMode === 'org') {
    return { building: '', unit: '', org: document.getElementById('org').value.trim() };
  }
  const buildingSelect = document.getElementById('building').value;
  const building = buildingSelect === '__custom__'
    ? document.getElementById('building-custom').value.trim()
    : buildingSelect;
  const unit = document.getElementById('unit').value.trim();
  return { building, unit, org: '' };
}

// "건물 호수 이름" 또는 "소속단체 이름" 형태의 이메일 본문용 수신인 주소 문자열 생성
function buildReceiverAddr(userName, { building, unit, org }) {
  if (org) return `${org} ${userName}`.trim();
  if (building && unit) return `${building} ${unit} ${userName}`.trim();
  return userName;
}

// 웹 등록 모달(submitMail)과 같은 규칙. 문제가 있으면 메시지, 없으면 null
function validateForm(userName, { building, unit, org }, locMode) {
  if (!userName) return '수신인 이름을 입력하세요';
  if (locMode === 'addr') {
    if (!building) return '건물명을 입력하세요';
    if (!unit) return '호수를 입력하세요';
  } else if (!org) {
    return '소속 단체를 입력하세요';
  }
  return null;
}

function resetForm() {
  document.getElementById('name').value = '';
  document.getElementById('sender').value = '';
  document.getElementById('unit').value = '';
  document.getElementById('org').value = '';
  document.getElementById('building').value = '우정정보관';
  document.getElementById('building-custom').value = '';
  document.getElementById('size').value = 'S';
  document.querySelector('input[name="mailType"][value="일반"]').checked = true;
  document.querySelector('input[name="locMode"][value="addr"]').checked = true;
  updateLocVisibility();
  document.getElementById('person-suggest').style.display = 'none';
}

// 현재 탭의 content.js에 메일 제목/본문 채우기 요청.
// 'filled'(채움) / 'no-compose'(작성창 없음) / 'no-tab'(웹메일 탭 아님) 중 하나를 돌려준다
function sendFill(payload) {
  return new Promise(resolve => {
    chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
      if (!tabs[0]) return resolve('no-tab');
      chrome.tabs.sendMessage(tabs[0].id, { type: 'FILL', ...payload }, (response) => {
        // 웹메일 탭이 아니면 content.js가 없어서 lastError가 설정된다
        if (chrome.runtime.lastError || !response) return resolve('no-tab');
        resolve(response.ok ? 'filled' : 'no-compose');
      });
    });
  });
}

function fillErrorMessage(fill) {
  return fill === 'no-compose'
    ? '⚠ 메일 작성창(글쓰기)을 먼저 열어 주세요'
    : '⚠ 메일 작성 탭(mail.korea.ac.kr)에서 실행하세요';
}

// mail_system(/api/mails)에 우편 등록. 성공 여부를 돌려준다
async function registerMail({ mailType, userName, senderAddr, loc, size }) {
  try {
    const res = await fetch(MAIL_SYSTEM_URL, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        name: userName,
        building: loc.building, unit: loc.unit, org: loc.org,
        mail_type: mailType,
        size,
        sender: senderAddr
      })
    });
    if (!res.ok) {
      console.warn('mail_system 등록 실패', res.status, await res.text());
      return false;
    }
    return true;
  } catch (err) {
    console.warn('mail_system 연결 실패', err);
    return false;
  }
}

// ── 수신인 이름 자동완성 (서버 등록 모달의 person-suggest 로직과 동일) ──

function selectPerson(name, building, unit, org) {
  document.getElementById('name').value = name;

  if (building && unit) {
    document.querySelector('input[name="locMode"][value="addr"]').checked = true;
    const buildingSelect = document.getElementById('building');
    const customInput = document.getElementById('building-custom');
    const matchOption = Array.from(buildingSelect.options).some(opt => opt.value === building);
    if (matchOption) {
      buildingSelect.value = building;
      customInput.value = '';
    } else {
      buildingSelect.value = '__custom__';
      customInput.value = building;
    }
    document.getElementById('unit').value = unit;
  } else {
    document.querySelector('input[name="locMode"][value="org"]').checked = true;
    document.getElementById('org').value = org || '';
  }

  updateLocVisibility();
  document.getElementById('person-suggest').style.display = 'none';
}

function renderPersonSuggest(matches) {
  const box = document.getElementById('person-suggest');
  box.innerHTML = '';
  matches.forEach(p => {
    const loc = (p.building && p.unit) ? `${p.building} ${p.unit}` : (p.org || '');

    const item = document.createElement('div');
    item.className = 'suggest-item';
    item.dataset.name = p.name;
    item.dataset.building = p.building || '';
    item.dataset.unit = p.unit || '';
    item.dataset.org = p.org || '';

    const nameSpan = document.createElement('span');
    nameSpan.className = 's-name';
    nameSpan.textContent = p.name;
    item.appendChild(nameSpan);

    if (loc) {
      const locSpan = document.createElement('span');
      locSpan.className = 's-loc';
      locSpan.textContent = loc;
      item.appendChild(locSpan);
    }

    box.appendChild(item);
  });
  box.style.display = matches.length ? '' : 'none';
}

async function showPersonSuggest(keyword) {
  const box = document.getElementById('person-suggest');
  if (!keyword) { box.style.display = 'none'; return; }

  // 캐시 없으면 최초 1회 로드
  if (personCache.length === 0) {
    try {
      const res = await fetch(PERSON_SYSTEM_URL);
      personCache = await res.json();
    } catch (err) {
      console.warn('수신인 목록 조회 실패 (서버 확인)', err);
      return;
    }
  }

  const kw = keyword.toLowerCase();
  const matches = personCache.filter(p => p.name.toLowerCase().includes(kw));
  renderPersonSuggest(matches);
}

document.getElementById('name').addEventListener('input', e => {
  showPersonSuggest(e.target.value.trim());
});

document.getElementById('person-suggest').addEventListener('click', e => {
  const item = e.target.closest('.suggest-item');
  if (!item) return;
  selectPerson(item.dataset.name, item.dataset.building, item.dataset.unit, item.dataset.org);
});

document.addEventListener('click', e => {
  if (!e.target.closest('#name') && !e.target.closest('#person-suggest')) {
    document.getElementById('person-suggest').style.display = 'none';
  }
});

const submitBtn = document.getElementById('submitBtn');

submitBtn.addEventListener('click', async () => {
  const mailType   = document.querySelector('input[name="mailType"]:checked').value;
  const locMode    = document.querySelector('input[name="locMode"]:checked').value;
  const userName   = document.getElementById('name').value.trim();
  const senderAddr = document.getElementById('sender').value.trim();
  const size       = document.getElementById('size').value;
  const loc        = readLocation();

  const error = validateForm(userName, loc, locMode);
  if (error) { setStatus('⚠ ' + error, 'err'); return; }

  submitBtn.disabled = true;
  setStatus('등록 중…');

  // 웹메일 탭에서 본문을 채운 경우에만 DB에 등록 (안내 메일 없이 등록되는 일이 없도록)
  const receiverAddr = buildReceiverAddr(userName, loc);
  const fill = await sendFill({ mailType, userName, senderAddr, receiverAddr });
  if (fill !== 'filled') {
    submitBtn.disabled = false;
    setStatus(fillErrorMessage(fill), 'err');
    return;
  }

  const registered = await registerMail({ mailType, userName, senderAddr, loc, size });
  submitBtn.disabled = false;

  if (!registered) {
    setStatus('⚠ 등록 실패 (서버 확인)', 'err');
    return;
  }
  setStatus('✅ 등록됨', 'ok');
  resetForm();
});

// ── 폐기 안내: 6개월 지난 우편의 수신인을 골라 안내 메일을 채운다 ──

document.querySelectorAll('input[name="mode"]').forEach(radio => {
  radio.addEventListener('change', () => {
    const disposal = document.querySelector('input[name="mode"]:checked').value === 'disposal';
    document.getElementById('arrival-panel').style.display = disposal ? 'none' : '';
    document.getElementById('disposal-panel').style.display = disposal ? '' : 'none';
    setStatus('');
    if (disposal) loadDisposalList();
  });
});

// 아직 안내하지 않은 폐기 대상 우편을 수신인별로 묶어 보여준다
async function loadDisposalList() {
  const list = document.getElementById('disposal-list');
  let data;
  try {
    const res = await fetch(MAIL_SYSTEM_URL);
    if (!res.ok) throw new Error(res.status);
    data = await res.json();
  } catch (err) {
    console.warn('폐기 대상 조회 실패', err);
    list.textContent = '';
    setStatus('⚠ 목록을 불러오지 못했습니다 (서버 확인)', 'err');
    return;
  }

  const byPerson = new Map();
  [...data['일반'], ...data['등기']].filter(m => m.disposal === '예약').forEach(m => {
    if (!byPerson.has(m.person_id)) byPerson.set(m.person_id, []);
    byPerson.get(m.person_id).push(m);
  });

  list.textContent = byPerson.size ? '' : '안내할 폐기 대상 우편이 없습니다';
  [...byPerson.values()]
    .sort((a, b) => a[0].name.localeCompare(b[0].name, 'ko'))
    .forEach(mails => {
      const p = mails[0];
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'disposal-item';
      [['s-name', p.name],
       ['s-loc', p.org || [p.building, p.unit].filter(Boolean).join(' ')],
       ['s-count', `${mails.length}건`]].forEach(([cls, text]) => {
        const span = document.createElement('span');
        span.className = cls;
        span.textContent = text;
        btn.appendChild(span);
      });
      btn.addEventListener('click', () => fillDisposal(mails));
      list.appendChild(btn);
    });
}

async function fillDisposal(mails) {
  const p = mails[0];
  const buttons = document.querySelectorAll('.disposal-item');
  buttons.forEach(b => { b.disabled = true; });
  setStatus('채우는 중…');

  const fill = await sendFill({
    disposal: true,
    userName: p.name,
    receiverAddr: buildReceiverAddr(p.name, p),
    deadline: p.disposal_by,
    mails: mails.map(m => ({ mailType: m.mail_type, sender: m.sender, receivedAt: m.received_at }))
  });
  if (fill !== 'filled') {
    buttons.forEach(b => { b.disabled = false; });
    setStatus(fillErrorMessage(fill), 'err');
    return;
  }

  // 본문을 채운 경우에만 안내 기록을 남긴다 (웹 장부에서 '대기 중'으로 바뀜)
  try {
    const res = await fetch(`${MAIL_SYSTEM_URL}/notified`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ids: mails.map(m => m.id) })
    });
    if (!res.ok) throw new Error(res.status);
  } catch (err) {
    console.warn('폐기 안내 기록 실패', err);
    buttons.forEach(b => { b.disabled = false; });
    setStatus('⚠ 본문은 채웠지만 안내 기록에 실패했습니다. 서버 확인 후 다시 눌러 주세요', 'err');
    return;
  }
  setStatus(`✅ ${p.name}님 폐기 안내 ${mails.length}건 채움`, 'ok');
  await loadDisposalList();
}
