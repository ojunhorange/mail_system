// content.js
// Thank you ChatGPT!!!

// 웹메일이 SPA라 받은편지함 등에서 처음 로드된 스크립트가 그대로 유지된 채
// "글쓰기" 화면으로 내부 라우팅되는 경우가 많다. 그래서 작성창 요소가 아직 안 생겼을 수 있으니
// 나타날 때까지 기다렸다가 채운다 (새로고침 없이도 동작하도록).
function waitForElement(selector, { root = document, timeout = 8000 } = {}) {
  return new Promise(resolve => {
    const existing = root.querySelector(selector);
    if (existing) return resolve(existing);

    const target = root.documentElement || root;
    const observer = new MutationObserver(() => {
      const el = root.querySelector(selector);
      if (el) {
        observer.disconnect();
        resolve(el);
      }
    });
    observer.observe(target, { childList: true, subtree: true });

    setTimeout(() => {
      observer.disconnect();
      resolve(root.querySelector(selector) || null);
    }, timeout);
  });
}

async function waitForIframeDoc(iframe, timeout = 8000) {
  const deadline = Date.now() + timeout;
  while (Date.now() < deadline) {
    const doc = iframe.contentDocument || (iframe.contentWindow && iframe.contentWindow.document);
    if (doc && doc.readyState !== 'loading') return doc;
    await new Promise(r => setTimeout(r, 100));
  }
  return iframe.contentDocument || (iframe.contentWindow && iframe.contentWindow.document) || null;
}

// popup.js 로부터의 FILL 메시지를 수신. 제목/본문을 채운 뒤 { ok } 로 응답한다
// (popup 은 이 응답을 보고 DB 등록 여부를 결정하므로, 비동기 작업이 끝날 때까지
//  포트를 열어 두려면 리스너가 true 를 반환해야 한다)
chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (message.type !== 'FILL') return;

  fillCompose(message)
    .then(ok => sendResponse({ ok }))
    .catch(err => {
      console.warn('🛑 fill failed', err);
      sendResponse({ ok: false });
    });
  return true;
});

// "2027-01-06" → "1월 6일(수)"
function koreanDate(iso) {
  const [y, m, d] = iso.split('-').map(Number);
  return `${m}월 ${d}일(${'일월화수목금토'[new Date(y, m - 1, d).getDay()]})`;
}

// 폐기 안내 본문 중 수령가능시간 앞까지. 우편이 없는 종류는 제목째 생략
function disposalText({ userName, receiverAddr, deadline, mails }) {
  const sections = ['일반', '등기'].map(type => {
    const lines = mails.filter(m => m.mailType === type)
      .sort((a, b) => a.receivedAt.localeCompare(b.receivedAt))  // 도착일 오름차순
      .map(m => `- 발신인: ${m.sender || '미상'} / 도착일: ${m.receivedAt}\n`);
    return lines.length ? `[${type}우편]\n${lines.join('')}\n` : '';
  }).join('');

  return `안녕하세요, 정보대학행정실 근로장학생입니다.
${userName}님 앞으로 도착한 아래 우편물이 6개월 이상 수령되지 않아 폐기 예정임을 안내드립니다.

수신인: ${receiverAddr}

${sections}${koreanDate(deadline)}까지 우정정보관 1층 로비에서 수령해주시길 바랍니다.
기한 내에 수령하지 않으시면 행정실에서 폐기할 예정입니다.
수령이 어려우시거나 바로 폐기하기를 희망하시면 메일로 답신해주시길 바랍니다.
`;
}

// 작성창의 제목/본문을 채운다. 작성창 요소를 찾지 못하면 false
async function fillCompose(message) {
  const { mailType, userName, senderAddr, receiverAddr } = message;
  // 1) 제목 입력란 채우기
  const titleInput = await waitForElement('input.hu-input.input-title');
  if (!titleInput) {
    console.warn('🛑 제목 입력란을 찾지 못했습니다 (작성창이 열려있는지 확인)');
    return false;
  }
  const titleText = message.disposal ? '[정보대학 행정실] 우편물 폐기 예정 안내'
    : mailType === '일반'
    ? '[정보대학 행정실] 일반우편 수령 안내'
    : '[정보대학 행정실] 등기우편 수령 안내';
  titleInput.value = titleText;
  titleInput.dispatchEvent(new Event('input', { bubbles: true }));

  // 2) 에디터 영역(se-contents) 채우기
  const editFrame = await waitForElement('iframe.se-contents-edit');
  if (!editFrame) {
    console.warn('🛑 cannot find the editing iframe');
    return false;
  }

  const frameDoc = await waitForIframeDoc(editFrame);
  if (!frameDoc) {
    console.warn('🛑 iframe document not accessible');
    return false;
  }

  const editor = await waitForElement('div.se-contents', { root: frameDoc });
  if (!editor) {
    console.warn('🛑 .se-contents not found inside iframe');
    return false;
  }

  const startingNormal = `안녕하세요, 정보대학행정실 근로장학생입니다.
${userName}님 앞으로 일반우편이 도착하여 안내드립니다.
`

  const startingPriority = `안녕하세요, 정보대학행정실 근로장학생입니다.
${userName}님 앞으로 등기우편이 도착하여 안내드립니다.
`

  const mainText = `발신인: ${senderAddr}
수신인: ${receiverAddr}

우정정보관 1층 로비에서 수령해주시길 바랍니다.
수령이 불필요하다 판단되어 행정실에서 폐기하기를 희망하시면 메일로 답신해주시길 바랍니다.
`

  const operatingTime = `* 수령가능시간:
	[월/수] 09:00~11:30 / 15:00~17:30
	[화] 09:00~10:15 / 13:00~15:00 / 16:30~17:30
	[목] 09:00~10:15 / 13:00~15:00
	[금] 09:00~11:30
	(점심시간: 12:00-13:00)
 `

  const arrivalText = (mailType === '일반' ? startingNormal : startingPriority) + '\n' + mainText;

  const editorText = (message.disposal ? disposalText(message) : arrivalText) +
    '\n' +
    operatingTime +
    '\n' +
    '감사합니다.\n\n';

  editor.innerText = editorText;
  editor.dispatchEvent(new Event('input', { bubbles: true }));
  return true;
}
