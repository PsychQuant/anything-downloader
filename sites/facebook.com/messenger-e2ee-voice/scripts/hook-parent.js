// 在 Messenger 父頁安裝攔截器，截獲解密後的音訊 Blob。
//
// 為什麼是父頁而不是播放器 iframe：blob URL 受同源限制，跨來源的
// fbsbx.com iframe 用不了 facebook.com 的 blob，所以解密後的資料一定先在父頁
// realm 產生，再以結構化複製交給 iframe。iframe 進不去，反而證明父頁攔得到。
//
// 安裝後讓語音訊息進入可視範圍並按播放，解密完成時 window.__adBig 會是那個 Blob。
// 攔截器隨頁面重新載入而消失；取完檔請重新載入分頁清除。
(() => {
  if (window.__adHooked) return 'already hooked';
  window.__adHooked = true;
  window.__adLog = { objectUrl: [], decrypt: [], port: 0, errors: [] };
  window.__adBig = null;

  // 只留下最大的一個非圖片 Blob。縮圖與 emoji 會製造大量噪音；
  // 8 KB 以下不可能是值得取回的錄音。
  const remember = (blob) => {
    if (!blob || typeof blob.size !== 'number') return;
    if (/^image\//.test(blob.type || '')) return;
    if (blob.size < 8000) return;
    if (!window.__adBig || blob.size > window.__adBig.size) window.__adBig = blob;
  };

  // 主要命中點。
  try {
    const orig = URL.createObjectURL.bind(URL);
    URL.createObjectURL = function (obj) {
      const url = orig(obj);
      try {
        window.__adLog.objectUrl.push({
          size: (obj && obj.size) || 0,
          type: (obj && obj.type) || '',
        });
        remember(obj);
      } catch (e) {}
      return url;
    };
  } catch (e) {
    window.__adLog.errors.push('createObjectURL: ' + e.message);
  }

  // 備援：Blob 也可能直接經 MessagePort 交給 iframe 而不先建 object URL。
  try {
    const origPost = MessagePort.prototype.postMessage;
    MessagePort.prototype.postMessage = function () {
      try {
        window.__adLog.port += 1;
        if (arguments[0] instanceof Blob) remember(arguments[0]);
      } catch (e) {}
      return origPost.apply(this, arguments);
    };
  } catch (e) {
    window.__adLog.errors.push('MessagePort: ' + e.message);
  }

  // 診斷用。2026-08-06 實測命中數為 0，代表解密不走 WebCrypto。
  // 留著是為了讓「沒命中」本身可被觀察到 —— 若哪天這裡開始有數字，
  // 表示站方換了實作，配方要重新探測。
  try {
    const origDecrypt = crypto.subtle.decrypt.bind(crypto.subtle);
    crypto.subtle.decrypt = function (alg, key, data) {
      return origDecrypt(alg, key, data).then(function (out) {
        try {
          window.__adLog.decrypt.push(
            ((alg && alg.name) || '?') + ' out=' + (out && out.byteLength)
          );
        } catch (e) {}
        return out;
      });
    };
  } catch (e) {
    window.__adLog.errors.push('subtle.decrypt: ' + e.message);
  }

  return 'hooked';
})()
