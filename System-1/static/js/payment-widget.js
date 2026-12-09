/* Shared balance/card/QR payment selector. */
(function () {
  "use strict";

  function optionValue(select) {
    return select && select.options[select.selectedIndex]
      ? select.options[select.selectedIndex].value
      : "";
  }

  function init(root) {
    if (root.dataset.paymentReady === "1") return;
    root.dataset.paymentReady = "1";
    const method = root.querySelector("[data-payment-method]");
    const rows = root.querySelectorAll("[data-source-row]");
    const sourceQr = root.querySelector("[data-source-qr]");
    const sourceName = root.querySelector("[data-source-name]");
    const scanSource = root.querySelector("[data-scan-source]");
    const normalFields = root.querySelector("[data-normal-card-fields]");
    const cardValue = root.querySelector("[data-card-value]");
    const normalPin = root.querySelector("[data-normal-pin]");
    const otherFields = root.querySelector("[data-other-card-fields]");
    const otherNumber = root.querySelector("[data-other-card-number]");
    const otherPin = root.querySelector("[data-other-card-pin]");
    const qrBox = root.querySelector(".qr-recipient-box");
    const recipient = root.querySelector("[data-recipient-qr]");
    const recipientName = root.querySelector("[data-recipient-name]");
    const recipientDetail = root.querySelector("[data-recipient-detail]");
    const scanButton = root.querySelector("[data-scan-qr]");
    const qrSource = root.querySelector("[data-qr-source]");
    const qrCardRow = root.querySelector("[data-qr-card-row]");
    const qrPinRow = root.querySelector("[data-qr-pin-row]");
    const qrCardPicker = root.querySelector("[data-qr-card-picker]");
    const qrCardValue = root.querySelector("[data-qr-card-value]");

    function cardPickerFor(value) {
      const row = root.querySelector('[data-source-row="' + value + '"]');
      return row ? row.querySelector("[data-card-picker]") : null;
    }

    function syncNormalCard() {
      const picker = cardPickerFor(method.value);
      if (cardValue) cardValue.value = optionValue(picker);
    }

    function hasScannedSource() {
      return Boolean(sourceQr && sourceQr.value);
    }

    function toggleRows() {
      const value = method.value;
      const cardMethod = ["debit_card", "prepaid_card", "credit_card"].includes(value);
      const otherCard = value === "other_card";
      rows.forEach((row) => row.classList.toggle("active", row.dataset.sourceRow === value));
      const scannedCardSource = hasScannedSource() && value !== "qr";
      if (normalFields) {
        normalFields.classList.toggle("d-none", (!cardMethod && !scannedCardSource) || otherCard);
      }
      if (normalPin) normalPin.required = (cardMethod || scannedCardSource) && !otherCard;
      if (otherFields) otherFields.classList.toggle("d-none", !otherCard);
      if (otherNumber) otherNumber.required = otherCard;
      if (otherPin) otherPin.required = otherCard;
      qrBox.classList.toggle("active", value === "qr");
      syncNormalCard();
    }

    function toggleQrSource() {
      if (!qrSource) return;
      const source = qrSource.value;
      const card = ["debit", "prepaid", "credit"].includes(source);
      if (qrCardRow) qrCardRow.classList.toggle("d-none", !card);
      if (qrPinRow) qrPinRow.classList.toggle("d-none", !(card || hasScannedSource()));
      if (qrCardPicker) {
        qrCardPicker.disabled = !card;
        Array.from(qrCardPicker.options).forEach((option) => {
          option.disabled = card && option.dataset.cardType && option.dataset.cardType !== source;
        });
        const chosen = qrCardPicker.options[qrCardPicker.selectedIndex];
        if (card && chosen && chosen.disabled) {
          const first = Array.from(qrCardPicker.options).find((option) => !option.disabled);
          if (first) qrCardPicker.value = first.value;
        }
      }
      if (qrCardValue) qrCardValue.value = card ? optionValue(qrCardPicker) : "";
    }

    method.addEventListener("change", () => {
      if (sourceQr && sourceQr.value) {
        sourceQr.value = "";
        if (sourceName) sourceName.textContent = "Using the selected payment method";
      }
      toggleRows();
      toggleQrSource();
    });
    root.querySelectorAll("[data-card-picker]").forEach((picker) => {
      picker.addEventListener("change", () => {
        syncNormalCard();
        toggleQrSource();
      });
    });
    if (qrSource) qrSource.addEventListener("change", toggleQrSource);
    if (qrCardPicker) qrCardPicker.addEventListener("change", toggleQrSource);

    if (scanSource && window.CFBQRScanner) {
      scanSource.addEventListener("click", () => {
        window.CFBQRScanner.open({
          mode: "source",
          resolveUrl: root.dataset.sourceResolveUrl || "/api/cards/source",
          onResult: (value, info) => {
            if (sourceQr) sourceQr.value = value;
            if (sourceName) {
              const card = info || {};
              const label = card.card_type ? card.card_type.toUpperCase() : "CARD";
              const last4 = card.card_number ? String(card.card_number).slice(-4) : "";
              sourceName.textContent = `Using ${label} card${last4 ? " ••••" + last4 : ""}` +
                (card.holder_name ? " — " + card.holder_name : "");
            }
            const option = Array.from(method.options).find(
              (item) => item.value === `${info && info.card_type}_card`);
            if (option) method.value = option.value;
            toggleRows();
            toggleQrSource();
          },
        });
      });
    }

    if (scanButton && window.CFBQRScanner) {
      scanButton.addEventListener("click", () => {
        window.CFBQRScanner.open({
          resolveUrl: root.dataset.resolveUrl || "/api/pay/resolve",
          onResult: (value, info) => {
            if (recipient) recipient.value = value;
            if (recipientName) {
              recipientName.textContent = (info && (info.display_name || info.holder_name || info.username)) || "Recipient verified";
            }
            if (recipientDetail) {
              const detail = [];
              if (info && info.card_number) detail.push("Card " + info.card_number);
              if (info && info.account_number) detail.push("Account " + info.account_number);
              if (info && info.card_type) detail.push(info.card_type.toUpperCase() + " card");
              recipientDetail.textContent = detail.join(" · ");
            }
            qrBox.classList.add("active");
            scanButton.innerHTML = '<i class="bi bi-check2-circle"></i> Recipient scanned';
          },
        });
      });
    }

    toggleRows();
    toggleQrSource();
  }

  function boot() {
    document.querySelectorAll("[data-payment-widget]").forEach(init);
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
  window.CFBPaymentWidget = { init: init, boot: boot };
})();
