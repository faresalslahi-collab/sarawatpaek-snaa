(() => {
  const list = document.querySelector("#transfers");
  const status = document.querySelector("#status");
  const refresh = document.querySelector("#refresh");
  const csrf = document.querySelector('meta[name="csrf-token"]').content;
  const api = "/api/method/kamra.sarawat_cash_receiver.";
  const enrollment = document.querySelector("#enroll-pin");
  if (enrollment) {
    refresh.disabled = true;
    enrollment.addEventListener("submit", async (event) => {
      event.preventDefault();
      const input = enrollment.elements.namedItem("new_pin");
      const button = enrollment.querySelector("button");
      const feedback = document.querySelector("#enrollment-status");
      if (button.disabled) return;
      button.disabled = true;
      try {
        const response = await fetch(api + "enroll_main_cash_pin", {
          method: "POST",
          headers: { "X-Frappe-CSRF-Token": csrf },
          body: new URLSearchParams({ pin: input.value }),
        });
        if (!response.ok || (await response.json()).message?.enrolled !== true) {
          throw new Error("enrollment");
        }
        location.reload();
      } catch {
        feedback.textContent = "تعذّر حفظ الرمز. حدّث الصفحة أو راجع المسؤول.";
      } finally {
        input.value = "";
        button.disabled = false;
      }
    });
    return;
  }
  let busy = false;
  function control(form, label, name, type) {
    const holder = document.createElement("label");
    holder.textContent = label + " ";
    const input = document.createElement("input");
    Object.assign(input, { name, type, required: true, autocomplete: "off" });
    input.inputMode = name === "pin" ? "numeric" : "decimal";
    holder.append(input);
    form.append(holder);
    return input;
  }
  async function load() {
    list.replaceChildren();
    const res = await fetch(api + "pending_main_cash", { cache: "no-store" });
    if (!res.ok) throw new Error("list");
    const { message: rows } = await res.json();
    for (const row of rows) {
      const li = document.createElement("li");
      const summary = document.createElement("p");
      summary.textContent = (row.from_terminal || "صندوق مرسل") + " | " +
        row.amount + " ر.ي | " + row.requested_at + " | " + row.name;
      li.append(summary);
      const form = document.createElement("form");
      const count = control(form, "النقد المستلم", "counted_amount", "text");
      const pin = control(form, "رمز الصندوق", "pin", "password");
      const button = document.createElement("button");
      button.type = "submit";
      button.textContent = "تأكيد الاستلام";
      form.append(button);
      form.addEventListener("submit", async (event) => {
        event.preventDefault();
        if (busy) return;
        busy = true;
        button.disabled = refresh.disabled = true;
        try {
          const receipt = await fetch(api + "receive_main_cash", {
            method: "POST",
            headers: { "X-Frappe-CSRF-Token": csrf },
            body: new URLSearchParams({ transfer: row.name,
              counted_amount: count.value.trim(), pin: pin.value }),
          });
          if (!receipt.ok) throw new Error("receive");
          const { message } = await receipt.json();
          if (message?.name !== row.name || message.status !== "Received") {
            throw new Error("unexpected");
          }
          li.remove();
          status.textContent = "تم تأكيد استلام " + row.name;
          try { await load(); } catch {
            status.textContent += ". تعذّر تحديث القائمة.";
          }
        } catch {
          status.textContent = "لم يمكن تأكيد الاستلام. حدّث القائمة وتحقّق من المبلغ والرمز قبل المحاولة مجددًا.";
        } finally {
          pin.value = "";
          button.disabled = refresh.disabled = busy = false;
        }
      });
      li.append(form);
      list.append(li);
    }
    if (!rows.length) list.textContent = "لا توجد تحويلات بانتظار الاستلام.";
  }
  async function refreshInbox() {
    if (busy) return;
    refresh.disabled = busy = true;
    status.textContent = "";
    try { await load(); } catch { status.textContent = "تعذّر فتح قائمة التحويلات."; }
    finally { refresh.disabled = busy = false; }
  }
  refresh.addEventListener("click", refreshInbox);
  refreshInbox();
})();
