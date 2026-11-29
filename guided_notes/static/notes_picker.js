const importMenu = document.querySelector("#notes-import-menu");
importMenu?.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && importMenu.open) {
    importMenu.open = false;
    importMenu.querySelector("summary").focus();
  }
});

const pickerForm = document.querySelector("#notes-picker-form");

function loadPicker() {
  return new Promise((resolve, reject) => {
    const script = document.createElement("script");
    const failed = () => {
      clearTimeout(deadline);
      script.remove();
      reject();
    };
    const deadline = setTimeout(failed, 15000);
    script.src = "https://apis.google.com/js/api.js";
    script.referrerPolicy = "strict-origin";
    script.onerror = failed;
    script.onload = () => {
      if (!window.gapi) {
        failed();
        return;
      }
      window.gapi.load("picker", {
        callback: () => {
          clearTimeout(deadline);
          resolve(window.google.picker);
        },
        onerror: failed,
        ontimeout: failed,
        timeout: 15000,
      });
    };
    document.head.append(script);
  });
}

if (pickerForm) {
  const button = pickerForm.querySelector("button");
  const status = pickerForm.querySelector("[role=status]");
  const mimeType = "application/vnd.google-apps.spreadsheet";
  let pickerReady;

  button.addEventListener("click", async () => {
    button.disabled = true;
    status.textContent = "正在開啟 Google 選檔…";
    try {
      pickerReady ??= loadPicker().catch((error) => {
        pickerReady = undefined;
        throw error;
      });
      const picker = await pickerReady;
      const response = await fetch(pickerForm.dataset.tokenUrl, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": pickerForm.elements.csrf_token.value,
        },
        body: JSON.stringify({ flow_id: pickerForm.elements.flow_id.value }),
        cache: "no-store",
        redirect: "error",
      });
      if (!response.ok) {
        status.textContent = response.status === 401
          ? "選檔授權已失效，請重新授權。"
          : "無法開啟選檔，請重試或回課程講義。";
        button.disabled = false;
        return;
      }
      const { access_token, developer_key, app_id, ticket } = await response.json();
      const view = new picker.DocsView(picker.ViewId.SPREADSHEETS)
        .setMimeTypes(mimeType).setMode(picker.DocsViewMode.LIST);
      const dialog = new picker.PickerBuilder().addView(view)
        .setSelectableMimeTypes(mimeType).setMaxItems(1)
        .setOAuthToken(access_token).setDeveloperKey(developer_key).setAppId(app_id)
        .setOrigin(location.origin)
        .setCallback((data) => {
          if (data.action === picker.Action.CANCEL) {
            status.textContent = "已取消選檔，可重試或回課程講義。";
            button.disabled = false;
            button.focus();
          } else if (data.action === picker.Action.ERROR) {
            status.textContent = "Google 選檔失敗，請重試或改用貼連結匯入。";
            button.disabled = false;
          } else if (data.action === picker.Action.PICKED) {
            const file = data.docs?.length === 1 ? data.docs[0] : null;
            if (!file || file.mimeType !== mimeType || !file.id) {
              status.textContent = "請選擇一份 Google 試算表。";
              button.disabled = false;
              return;
            }
            pickerForm.elements.file_id.value = file.id;
            pickerForm.elements.ticket.value = ticket;
            pickerForm.requestSubmit();
          }
        }).build();
      dialog.setVisible(true);
      status.textContent = "";
    } catch {
      status.textContent = "無法顯示 Google 選檔，請檢查網路及瀏覽器是否封鎖選檔視窗，再重試或改貼連結。";
      button.disabled = false;
    }
  });
}
