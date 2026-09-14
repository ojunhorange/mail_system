// popup.js

const MAIL_SYSTEM_URL = 'http://localhost:8000/api/mails';

// 위치 입력방식(건물/호수 ↔ 소속단체) 토글
document.querySelectorAll('input[name="locMode"]').forEach(radio => {
  radio.addEventListener('change', e => {
    const isAddr = e.target.value === 'addr';
    document.getElementById('group-building').style.display = isAddr ? '' : 'none';
    document.getElementById('group-unit').style.display = isAddr ? '' : 'none';
    document.getElementById('group-building-custom').style.display =
      (isAddr && document.getElementById('building').value === '__custom__') ? '' : 'none';
    document.getElementById('group-org').style.display = isAddr ? 'none' : '';
  });
});

// 건물 선택 "기타(직접입력)" 토글
document.getElementById('building').addEventListener('change', e => {
  document.getElementById('group-building-custom').style.display =
    e.target.value === '__custom__' ? '' : 'none';
});

function setStatus(text) {
  document.getElementById('status').textContent = text;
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

// mail_system(/api/mails)에 우편 등록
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
      setStatus('⚠ 등록 실패 (서버 확인)');
      return;
    }
    setStatus('✅ 등록됨');
  } catch (err) {
    console.warn('mail_system 연결 실패', err);
    setStatus('⚠ 등록 실패 (서버 확인)');
  }
}

// 1) 팝업 내 "입력" 버튼 클릭 리스너 등록
document.getElementById('submitBtn').addEventListener('click', () => {
  // 2) 팝업 내 폼 값 읽어오기
  const mailType   = document.querySelector('input[name="mailType"]:checked').value;
  const userName   = document.getElementById('name').value.trim();
  const senderAddr = document.getElementById('sender').value.trim();
  const size       = document.getElementById('size').value;
  const loc        = readLocation();
  const receiverAddr = buildReceiverAddr(userName, loc);

  // 3) 현재 활성 탭에 메시지 전송 (메일 제목/본문 채우기)
  chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
    chrome.tabs.sendMessage(
      tabs[0].id,
      {
        type: 'FILL',
        mailType,
        userName,
        senderAddr,
        receiverAddr
      }
    );
  });

  // 4) mail_system에도 자동 등록 (이메일 채우기와 독립적으로 동작)
  registerMail({ mailType, userName, senderAddr, loc, size });
});
