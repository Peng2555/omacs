(function () {
  "use strict";

  const params = new URLSearchParams(location.search);
  const token = params.get("token") || "";
  const button = document.querySelector("#scan-confirm");
  const nickname = document.querySelector("#scan-nickname");
  const status = document.querySelector("#scan-status");

  button.addEventListener("click", async () => {
    if (!token) {
      status.textContent = "缺少登录 token。";
      return;
    }
    button.disabled = true;
    status.textContent = "正在确认...";
    try {
      const response = await fetch("/api/auth/wechat/local/confirm", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token, nickname: nickname.value.trim() || "微信用户" }),
      });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.error || "确认失败");
      status.textContent = "已确认登录，请回到电脑端页面。";
    } catch (error) {
      status.textContent = error.message;
      button.disabled = false;
    }
  });
})();
