"use strict";

const elements = {
  orderRequest: document.getElementById("order-request"),
  requestFeedback: document.getElementById("request-feedback"),
  previewButton: document.getElementById("preview-order"),
  originalRequest: document.getElementById("original-request"),
  originalRequestText: document.getElementById("original-request-text"),
  reviewItems: document.getElementById("review-items"),
  reviewFeedback: document.getElementById("review-feedback"),
  confirmationPrompt: document.getElementById("confirmation-prompt"),
  confirmationInput: document.getElementById("confirmation-input"),
  addItemButton: document.getElementById("add-item"),
  latitude: document.getElementById("latitude"),
  longitude: document.getElementById("longitude"),
  submitButton: document.getElementById("submit-order"),
  submissionFeedback: document.getElementById("submission-feedback"),
  storeResults: document.getElementById("store-results"),
  unfulfilledResults: document.getElementById("unfulfilled-results"),
  trackingOrderId: document.getElementById("tracking-order-id"),
  parentStatus: document.getElementById("parent-status"),
  trackingFeedback: document.getElementById("tracking-feedback"),
  refreshTrackingButton: document.getElementById("refresh-tracking"),
  audioButton: document.getElementById("enable-audio-announcements"),
};

const state = {
  items: [],
  previewedRequest: "",
  originalRequest: "",
  orderId: null,
  unfulfilledItems: [],
  submittedForCurrentDraft: false,
  isBusy: false,
  audioEnabled: false,
  trackingSnapshotSeeded: false,
  trackedStoreStatuses: new Map(),
  confirmationPending: false,
  confirmationProcessing: false,
  confirmationSnapshot: null,
};

const confirmationCommands = new Map([
  ["confirm", "confirm"],
  ["confirm order", "confirm"],
  ["yes", "confirm"],
  ["yes confirm", "confirm"],
  ["haan", "confirm"],
  ["haan confirm karo", "confirm"],
  ["cancel", "cancel"],
  ["cancel order", "cancel"],
  ["no", "cancel"],
  ["nahi", "cancel"],
  ["nahi cancel karo", "cancel"],
  ["change", "change"],
  ["change order", "change"],
  ["edit", "change"],
  ["edit order", "change"],
]);

function normalizeConfirmationText(text) {
  return text
    .trim()
    .toLowerCase()
    .replace(/,/g, " ")
    .replace(/[.!?]+$/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

function speechSynthesisAvailable() {
  try {
    return (
      typeof window.speechSynthesis !== "undefined" &&
      typeof window.SpeechSynthesisUtterance === "function"
    );
  } catch {
    return false;
  }
}

function announce(text) {
  if (!state.audioEnabled) {
    return;
  }

  try {
    if (!speechSynthesisAvailable()) {
      return;
    }
    window.speechSynthesis.speak(new window.SpeechSynthesisUtterance(text));
  } catch {
    // Audio is optional and must not interrupt order operations.
  }
}

function integerToWords(value) {
  const smallNumbers = [
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
  ];
  const tens = [
    "",
    "",
    "twenty",
    "thirty",
    "forty",
    "fifty",
    "sixty",
    "seventy",
    "eighty",
    "ninety",
  ];

  if (value < smallNumbers.length) {
    return smallNumbers[value];
  }
  if (value < 100) {
    const remainder = value % 10;
    return `${tens[Math.floor(value / 10)]}${
      remainder === 0 ? "" : ` ${smallNumbers[remainder]}`
    }`;
  }
  if (value < 1_000) {
    const remainder = value % 100;
    return `${smallNumbers[Math.floor(value / 100)]} hundred${
      remainder === 0 ? "" : ` ${integerToWords(remainder)}`
    }`;
  }
  if (value < 1_000_000) {
    const remainder = value % 1_000;
    return `${integerToWords(Math.floor(value / 1_000))} thousand${
      remainder === 0 ? "" : ` ${integerToWords(remainder)}`
    }`;
  }
  if (value < 1_000_000_000) {
    const remainder = value % 1_000_000;
    return `${integerToWords(Math.floor(value / 1_000_000))} million${
      remainder === 0 ? "" : ` ${integerToWords(remainder)}`
    }`;
  }
  return String(value);
}

function quantityToWords(quantity) {
  if (Number.isInteger(quantity)) {
    return integerToWords(quantity);
  }

  const quantityText = String(quantity);
  const [whole, fraction] = quantityText.split(".");
  if (!fraction) {
    return quantityText;
  }
  const fractionalWords = [...fraction]
    .map((digit) => integerToWords(Number(digit)))
    .join(" ");
  return `${integerToWords(Number(whole))} point ${fractionalWords}`;
}

function spokenOrderItem(item) {
  if (
    !item ||
    typeof item !== "object" ||
    typeof item.product !== "string" ||
    !item.product.trim() ||
    typeof item.unit !== "string" ||
    !item.unit.trim() ||
    typeof item.quantity !== "number" ||
    !Number.isFinite(item.quantity) ||
    item.quantity <= 0
  ) {
    return null;
  }

  const singular = item.quantity === 1;
  const unitNames = {
    litre: singular ? "litre" : "litres",
    ml: singular ? "millilitre" : "millilitres",
    kg: singular ? "kilogram" : "kilograms",
    packet: singular ? "packet" : "packets",
    piece: singular ? "piece" : "pieces",
    dozen: "dozen",
  };
  const unitName = unitNames[item.unit];
  if (!unitName) {
    return null;
  }

  const unitPhrase =
    item.unit === "dozen"
      ? `${unitName} ${item.product}`
      : `${unitName} of ${item.product}`;
  return `${quantityToWords(item.quantity)} ${unitPhrase}`;
}

function joinSpokenItems(items) {
  if (items.length < 2) {
    return items[0] || "";
  }
  if (items.length === 2) {
    return `${items[0]} and ${items[1]}`;
  }
  return `${items.slice(0, -1).join(", ")}, and ${items.at(-1)}`;
}

function enableAudioAnnouncements() {
  if (!speechSynthesisAvailable()) {
    setFeedback(
      elements.trackingFeedback,
      "Audio announcements are not supported in this browser.",
      "error",
    );
    return;
  }

  state.audioEnabled = true;
  setFeedback(
    elements.trackingFeedback,
    "Audio announcements enabled.",
    "success",
  );
  announce("Audio announcements enabled.");
}

function setFeedback(element, message, kind = "info") {
  element.textContent = message;
  element.dataset.kind = kind;
  element.hidden = message.length === 0;
}

function clearPendingConfirmation() {
  state.confirmationPending = false;
  state.confirmationProcessing = false;
  state.confirmationSnapshot = null;
  elements.confirmationInput.value = "";
  elements.confirmationPrompt.hidden = true;
}

function currentConfirmationSnapshot() {
  return JSON.stringify({
    request: state.previewedRequest,
    items: state.items,
  });
}

function reviewedItemsAnnouncement() {
  const spokenItems = state.items.map((item) =>
    spokenOrderItem({
      product: item.product.trim(),
      quantity: Number(item.quantity),
      unit: item.unit.trim(),
    }),
  );
  if (spokenItems.length === 0 || spokenItems.some((item) => !item)) {
    return null;
  }

  return `I understood your order as ${joinSpokenItems(
    spokenItems,
  )}. Say confirm order, cancel order, or change order.`;
}

function beginPendingConfirmation() {
  state.confirmationPending = true;
  state.confirmationSnapshot = currentConfirmationSnapshot();
  elements.confirmationInput.value = "";
  elements.confirmationPrompt.hidden = false;
  setFeedback(
    elements.reviewFeedback,
    "Say or type confirm order, cancel order, or change order.",
    "info",
  );

  const announcement = reviewedItemsAnnouncement();
  if (announcement) {
    announce(announcement);
  }
}

async function processConfirmation() {
  if (
    !state.confirmationPending ||
    state.confirmationProcessing ||
    state.isBusy
  ) {
    return;
  }

  const commandText = normalizeConfirmationText(
    elements.confirmationInput.value,
  );
  const command = confirmationCommands.get(commandText);
  if (!command) {
    const prompt = "Please repeat: confirm order, cancel order, or change order.";
    setFeedback(elements.reviewFeedback, prompt, "error");
    announce(prompt);
    return;
  }

  if (command === "confirm") {
    if (
      state.submittedForCurrentDraft ||
      state.previewedRequest !== elements.orderRequest.value.trim() ||
      state.confirmationSnapshot !== currentConfirmationSnapshot()
    ) {
      clearPendingConfirmation();
      setFeedback(
        elements.reviewFeedback,
        "This preview is no longer current. Preview your order again.",
        "error",
      );
      return;
    }

    state.confirmationProcessing = true;
    elements.confirmationInput.value = "";
    updateButtons();
    try {
      await submitOrder();
    } finally {
      state.confirmationProcessing = false;
      if (state.submittedForCurrentDraft) {
        clearPendingConfirmation();
      }
      updateButtons();
    }
    return;
  }

  clearPendingConfirmation();
  if (command === "cancel") {
    setFeedback(
      elements.submissionFeedback,
      "Order was not submitted. Your reviewed items are still available.",
      "info",
    );
    return;
  }

  setFeedback(
    elements.reviewFeedback,
    "Edit your reviewed items or request, then preview again.",
    "info",
  );
  const firstReviewInput = elements.reviewItems.querySelector("input");
  if (firstReviewInput) {
    firstReviewInput.focus();
  } else {
    elements.orderRequest.focus();
  }
}

function makeElement(tagName, className, text) {
  const element = document.createElement(tagName);
  if (className) {
    element.className = className;
  }
  if (text !== undefined) {
    element.textContent = text;
  }
  return element;
}

function showEmptyState(container, message) {
  const emptyState = makeElement("div", "empty-state");
  emptyState.append(makeElement("p", "", message));
  container.replaceChildren(emptyState);
}

function renderStoreOrders(storeOrders) {
  if (!Array.isArray(storeOrders) || storeOrders.length === 0) {
    showEmptyState(elements.storeResults, "No store assignments to display.");
    return;
  }

  const cards = storeOrders.map((storeOrder) => {
    const card = makeElement("article", "store-card");
    const heading = makeElement("div", "store-card-heading");
    const identity = makeElement("div", "");
    identity.append(
      makeElement("h4", "store-name", storeOrder.store_name),
      makeElement("p", "store-address", storeOrder.store_address),
    );
    heading.append(
      identity,
      makeElement("span", "store-status", storeOrder.status),
    );
    card.append(heading);

    const itemList = makeElement("ul", "item-list");
    for (const assignedLine of storeOrder.assigned_items || []) {
      itemList.append(
        makeElement("li", "", formatOrderItem(assignedLine.item)),
      );
    }
    card.append(itemList);
    if (storeOrder.status === "ready_for_pickup") {
      const collectButton = makeElement(
        "button",
        "button button-secondary",
        "Confirm collection",
      );
      collectButton.type = "button";
      collectButton.setAttribute(
        "aria-label",
        `Confirm collection from ${storeOrder.store_name}`,
      );
      collectButton.addEventListener("click", () => {
        confirmCollection(storeOrder.store_order_id);
      });
      card.append(collectButton);
    }
    return card;
  });
  elements.storeResults.replaceChildren(...cards);
}

function renderUnfulfilledItems(unfulfilledItems) {
  if (!Array.isArray(unfulfilledItems) || unfulfilledItems.length === 0) {
    showEmptyState(
      elements.unfulfilledResults,
      "No requested items are unfulfilled.",
    );
    return;
  }

  const list = makeElement("ul", "unfulfilled-list");
  for (const unfulfilled of unfulfilledItems) {
    const listItem = makeElement("li", "unfulfilled-item");
    const item = unfulfilled.order_line && unfulfilled.order_line.item;
    listItem.append(
      makeElement("strong", "", formatOrderItem(item)),
      makeElement("p", "", unfulfilled.reason),
    );
    list.append(listItem);
  }
  elements.unfulfilledResults.replaceChildren(list);
}

function formatOrderItem(item) {
  if (!item) {
    return "Item details unavailable";
  }
  return `${item.quantity} ${item.unit} ${item.product}`;
}

function clearOrderDisplay() {
  clearPendingConfirmation();
  state.orderId = null;
  state.unfulfilledItems = [];
  state.submittedForCurrentDraft = false;
  state.trackingSnapshotSeeded = false;
  state.trackedStoreStatuses.clear();
  elements.trackingOrderId.textContent = "Not created yet";
  elements.parentStatus.textContent = "No order submitted yet";
  renderStoreOrders([]);
  renderUnfulfilledItems([]);
  setFeedback(elements.submissionFeedback, "");
  setFeedback(elements.trackingFeedback, "");
  updateButtons();
}

function updateButtons() {
  const requestText = elements.orderRequest.value.trim();
  const requestMatchesPreview =
    state.previewedRequest.length > 0 &&
    state.previewedRequest === requestText;

  elements.orderRequest.disabled = state.isBusy;
  elements.latitude.disabled = state.isBusy;
  elements.longitude.disabled = state.isBusy;
  elements.previewButton.disabled = state.isBusy || requestText.length === 0;
  elements.addItemButton.disabled =
    state.isBusy || !requestMatchesPreview;
  elements.submitButton.disabled =
    state.isBusy ||
    !requestMatchesPreview ||
    state.items.length === 0 ||
    state.submittedForCurrentDraft;
  elements.confirmationInput.disabled =
    state.isBusy || state.confirmationProcessing;
  elements.refreshTrackingButton.disabled =
    state.isBusy || !state.orderId;

  for (const control of elements.reviewItems.querySelectorAll("input, button")) {
    control.disabled = state.isBusy;
  }
  for (const button of elements.storeResults.querySelectorAll("button")) {
    button.disabled = state.isBusy;
  }
}

function renderReviewItems() {
  if (state.items.length === 0) {
    showEmptyState(
      elements.reviewItems,
      "Preview your request to review products, quantities, and units.",
    );
    updateButtons();
    return;
  }

  const itemRows = state.items.map((item, index) => {
    const fieldset = makeElement("fieldset", "review-item");
    fieldset.append(
      makeElement("legend", "", `Item ${index + 1}`),
    );

    const fields = makeElement("div", "review-fields");
    for (const [property, labelText, inputType] of [
      ["product", "Product", "text"],
      ["quantity", "Quantity", "number"],
      ["unit", "Unit", "text"],
    ]) {
      const field = makeElement("div", "review-field");
      const inputId = `review-${index}-${property}`;
      const label = makeElement("label", "", labelText);
      label.htmlFor = inputId;

      const input = makeElement("input", "");
      input.id = inputId;
      input.name = inputId;
      input.type = inputType;
      input.value = String(item[property] ?? "");
      input.required = true;
      if (property === "quantity") {
        input.min = "0";
        input.step = "any";
        input.inputMode = "decimal";
      }
      input.addEventListener("input", () => {
        item[property] = input.value;
        clearOrderDisplay();
        setFeedback(elements.reviewFeedback, "");
        updateButtons();
      });

      field.append(label, input);
      fields.append(field);
    }

    const removeButton = makeElement("button", "button button-remove", "Remove");
    removeButton.type = "button";
    removeButton.setAttribute("aria-label", `Remove item ${index + 1}`);
    removeButton.addEventListener("click", () => {
      state.items.splice(index, 1);
      clearOrderDisplay();
      renderReviewItems();
      setFeedback(elements.reviewFeedback, "");
    });

    fieldset.append(fields, removeButton);
    return fieldset;
  });

  elements.reviewItems.replaceChildren(...itemRows);
  updateButtons();
}

function resetForPreview() {
  clearPendingConfirmation();
  state.items = [];
  state.previewedRequest = "";
  state.originalRequest = "";
  elements.originalRequestText.textContent = "";
  elements.originalRequest.hidden = true;
  clearOrderDisplay();
  renderReviewItems();
  setFeedback(elements.requestFeedback, "");
  setFeedback(elements.reviewFeedback, "");
}

function invalidatePreview() {
  if (!state.previewedRequest) {
    updateButtons();
    return;
  }

  state.items = [];
  state.previewedRequest = "";
  state.originalRequest = "";
  elements.originalRequestText.textContent = "";
  elements.originalRequest.hidden = true;
  clearOrderDisplay();
  renderReviewItems();
  setFeedback(
    elements.reviewFeedback,
    "Your request changed. Preview it again before submitting.",
    "info",
  );
}

function validationMessage(detail) {
  if (typeof detail === "string") {
    return detail;
  }
  if (Array.isArray(detail)) {
    const messages = detail.map((issue) => {
      const location = Array.isArray(issue.loc)
        ? issue.loc.filter((part) => part !== "body").join(" > ")
        : "";
      const message = typeof issue.msg === "string"
        ? issue.msg
        : "Check this value";
      return location ? `${location}: ${message}` : message;
    });
    if (messages.length > 0) {
      return messages.join("; ");
    }
  }
  return "Please check the entered values and try again.";
}

function httpErrorMessage(status, payload) {
  if (status === 422) {
    return validationMessage(payload && payload.detail);
  }
  if (status === 404) {
    return "The requested order could not be found.";
  }
  if (status >= 500) {
    return "LocalVoice is temporarily unavailable. Please try again later.";
  }
  if (payload && typeof payload.message === "string") {
    return payload.message;
  }
  if (payload && typeof payload.detail === "string") {
    return payload.detail;
  }
  return `The request could not be completed (HTTP ${status}).`;
}

async function requestJson(path, options = {}) {
  let response;
  try {
    response = await fetch(path, {
      headers: { Accept: "application/json" },
      ...options,
    });
  } catch {
    throw new Error(
      "Could not reach LocalVoice. Check your connection and try again.",
    );
  }

  let payload = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  return { response, payload };
}

function validateReviewedItems() {
  const errors = [];
  if (state.items.length === 0) {
    errors.push("Add at least one item to your order.");
    return errors;
  }

  state.items.forEach((item, index) => {
    const line = index + 1;
    if (typeof item.product !== "string" || !item.product.trim()) {
      errors.push(`Item ${line}: enter a product.`);
    }

    const quantity = Number(item.quantity);
    if (
      String(item.quantity).trim() === "" ||
      !Number.isFinite(quantity) ||
      quantity <= 0
    ) {
      errors.push(`Item ${line}: quantity must be greater than zero.`);
    }

    if (typeof item.unit !== "string" || !item.unit.trim()) {
      errors.push(`Item ${line}: enter a unit.`);
    } else if (item.unit !== item.unit.trim().toLowerCase()) {
      errors.push(`Item ${line}: unit must use lowercase spelling.`);
    }
  });
  return errors;
}

function validateLocation() {
  const latitudeText = elements.latitude.value.trim();
  const longitudeText = elements.longitude.value.trim();
  if (!latitudeText || !longitudeText) {
    return "Enter both latitude and longitude.";
  }

  const latitude = Number(latitudeText);
  const longitude = Number(longitudeText);
  if (!Number.isFinite(latitude) || latitude < -90 || latitude > 90) {
    return "Latitude must be between -90 and 90.";
  }
  if (!Number.isFinite(longitude) || longitude < -180 || longitude > 180) {
    return "Longitude must be between -180 and 180.";
  }
  return "";
}

async function previewOrder() {
  if (state.isBusy) {
    return;
  }
  const text = elements.orderRequest.value;
  const trimmedText = text.trim();
  if (!trimmedText) {
    setFeedback(elements.requestFeedback, "Enter a shopping request first.", "error");
    elements.orderRequest.focus();
    return;
  }

  resetForPreview();
  setFeedback(elements.requestFeedback, "Understanding your request…", "info");
  state.isBusy = true;
  updateButtons();

  try {
    const { response, payload } = await requestJson("/orders/preview", {
      method: "POST",
      headers: {
        Accept: "application/json",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ text }),
    });

    if (!response.ok) {
      setFeedback(
        elements.requestFeedback,
        httpErrorMessage(response.status, payload),
        "error",
      );
      return;
    }
    if (!payload || !Array.isArray(payload.items) || payload.items.length === 0) {
      setFeedback(
        elements.requestFeedback,
        "The preview response did not contain any order items.",
        "error",
      );
      return;
    }

    state.items = payload.items.map((item) => ({
      product: String(item.product ?? ""),
      quantity: String(item.quantity ?? ""),
      unit: String(item.unit ?? ""),
    }));
    state.previewedRequest = trimmedText;
    state.originalRequest = text;
    elements.originalRequestText.textContent = state.originalRequest;
    elements.originalRequest.hidden = false;
    renderReviewItems();
    setFeedback(
      elements.requestFeedback,
      "Review the interpreted items and make any corrections before submitting.",
      "success",
    );
    beginPendingConfirmation();
  } catch (error) {
    setFeedback(
      elements.requestFeedback,
      error instanceof Error ? error.message : "The preview could not be completed.",
      "error",
    );
  } finally {
    state.isBusy = false;
    updateButtons();
    if (state.confirmationPending) {
      elements.confirmationInput.focus();
    }
  }
}

function renderSubmission(payload) {
  state.orderId = payload.order_id;
  state.unfulfilledItems = Array.isArray(payload.unfulfilled_items)
    ? payload.unfulfilled_items
    : [];
  state.trackingSnapshotSeeded = false;
  state.trackedStoreStatuses.clear();
  elements.trackingOrderId.textContent = state.orderId;
  elements.parentStatus.textContent = payload.customer_order_status;
  renderStoreOrders(payload.store_orders);
  renderUnfulfilledItems(state.unfulfilledItems);
}

function updateTrackingSnapshot(storeOrders) {
  const currentOrders = new Map();
  for (const storeOrder of storeOrders) {
    if (
      storeOrder &&
      typeof storeOrder.store_order_id === "string" &&
      typeof storeOrder.status === "string"
    ) {
      currentOrders.set(storeOrder.store_order_id, storeOrder);
    }
  }

  if (!state.trackingSnapshotSeeded) {
    state.trackingSnapshotSeeded = true;
    for (const [storeOrderId, storeOrder] of currentOrders) {
      state.trackedStoreStatuses.set(storeOrderId, storeOrder.status);
    }
    return;
  }

  for (const [storeOrderId, storeOrder] of currentOrders) {
    const previousStatus = state.trackedStoreStatuses.get(storeOrderId);
    if (
      previousStatus !== undefined &&
      previousStatus !== "ready_for_pickup" &&
      storeOrder.status === "ready_for_pickup"
    ) {
      const storeName =
        typeof storeOrder.store_name === "string" &&
        storeOrder.store_name.length > 0
          ? storeOrder.store_name
          : "A store";
      announce(`${storeName} is ready for pickup.`);
    }
    state.trackedStoreStatuses.set(storeOrderId, storeOrder.status);
  }
}

function renderConflict(payload) {
  state.orderId = null;
  state.unfulfilledItems = Array.isArray(payload && payload.unfulfilled_items)
    ? payload.unfulfilled_items
    : [];
  elements.trackingOrderId.textContent = "No order was created";
  elements.parentStatus.textContent = "Order not created";
  renderStoreOrders([]);
  renderUnfulfilledItems(state.unfulfilledItems);
  setFeedback(
    elements.submissionFeedback,
    `No order was created. ${
      payload && typeof payload.message === "string"
        ? payload.message
        : "No requested items could be assigned to a store."
    }`,
    "error",
  );
}

async function submitOrder() {
  if (
    state.isBusy ||
    state.submittedForCurrentDraft ||
    state.previewedRequest !== elements.orderRequest.value.trim()
  ) {
    return;
  }

  const itemErrors = validateReviewedItems();
  if (itemErrors.length > 0) {
    setFeedback(elements.reviewFeedback, itemErrors.join(" "), "error");
    elements.reviewItems.querySelector("input")?.focus();
    return;
  }

  const locationError = validateLocation();
  if (locationError) {
    setFeedback(elements.submissionFeedback, locationError, "error");
    elements.latitude.focus();
    return;
  }

  setFeedback(elements.reviewFeedback, "");
  setFeedback(elements.submissionFeedback, "Submitting your order…", "info");
  state.isBusy = true;
  updateButtons();

  const requestBody = {
    order: {
      items: state.items.map((item) => ({
        product: item.product.trim(),
        quantity: Number(item.quantity),
        unit: item.unit,
      })),
    },
    customer_location: {
      latitude: Number(elements.latitude.value),
      longitude: Number(elements.longitude.value),
    },
  };

  try {
    const { response, payload } = await requestJson("/orders", {
      method: "POST",
      headers: {
        Accept: "application/json",
        "Content-Type": "application/json",
      },
      body: JSON.stringify(requestBody),
    });

    if (response.status === 409) {
      renderConflict(payload);
      return;
    }
    if (!response.ok) {
      setFeedback(
        elements.submissionFeedback,
        httpErrorMessage(response.status, payload),
        "error",
      );
      return;
    }

    state.submittedForCurrentDraft = true;
    clearPendingConfirmation();
    if (
      response.status !== 201 ||
      !payload ||
      typeof payload.order_id !== "string" ||
      !Array.isArray(payload.store_orders)
    ) {
      setFeedback(
        elements.submissionFeedback,
        "The order may have been created, but its response could not be read. Avoid resubmitting this draft.",
        "error",
      );
      return;
    }

    renderSubmission(payload);
    setFeedback(
      elements.submissionFeedback,
      "Your order was created successfully.",
      "success",
    );
    announce("Your order was placed successfully.");
  } catch (error) {
    setFeedback(
      elements.submissionFeedback,
      error instanceof Error
        ? error.message
        : "The order could not be submitted. Please try again.",
      "error",
    );
  } finally {
    state.isBusy = false;
    updateButtons();
  }
}

async function refreshTracking() {
  if (state.isBusy || !state.orderId) {
    return;
  }

  const orderId = state.orderId;
  setFeedback(elements.trackingFeedback, "Refreshing order status…", "info");
  state.isBusy = true;
  updateButtons();

  try {
    const { response, payload } = await requestJson(
      `/orders/${encodeURIComponent(orderId)}/tracking`,
    );
    if (!response.ok) {
      setFeedback(
        elements.trackingFeedback,
        httpErrorMessage(response.status, payload),
        "error",
      );
      return;
    }
    if (
      !payload ||
      payload.order_id !== orderId ||
      !Array.isArray(payload.store_orders)
    ) {
      setFeedback(
        elements.trackingFeedback,
        "The tracking response could not be read.",
        "error",
      );
      return;
    }

    updateTrackingSnapshot(payload.store_orders);
    elements.parentStatus.textContent = payload.customer_order_status;
    renderStoreOrders(payload.store_orders);
    renderUnfulfilledItems(state.unfulfilledItems);
    setFeedback(elements.trackingFeedback, "Order status refreshed.", "success");
  } catch (error) {
    setFeedback(
      elements.trackingFeedback,
      error instanceof Error
        ? error.message
        : "Order tracking could not be refreshed.",
      "error",
    );
  } finally {
    state.isBusy = false;
    updateButtons();
  }
}

async function confirmCollection(storeOrderId) {
  if (state.isBusy || !state.orderId) {
    return;
  }

  const orderId = state.orderId;
  setFeedback(elements.trackingFeedback, "Confirming collection…", "info");
  state.isBusy = true;
  updateButtons();

  try {
    const { response, payload } = await requestJson(
      `/orders/${encodeURIComponent(orderId)}/store-orders/${encodeURIComponent(
        storeOrderId,
      )}/collect`,
      { method: "POST" },
    );
    if (!response.ok) {
      setFeedback(
        elements.trackingFeedback,
        httpErrorMessage(response.status, payload),
        "error",
      );
      return;
    }
    if (
      !payload ||
      payload.order_id !== orderId ||
      !Array.isArray(payload.store_orders)
    ) {
      setFeedback(
        elements.trackingFeedback,
        "The collection response could not be read.",
        "error",
      );
      return;
    }

    elements.parentStatus.textContent = payload.customer_order_status;
    renderStoreOrders(payload.store_orders);
    renderUnfulfilledItems(state.unfulfilledItems);
    setFeedback(elements.trackingFeedback, "Collection confirmed.", "success");
  } catch (error) {
    setFeedback(
      elements.trackingFeedback,
      error instanceof Error
        ? error.message
        : "Collection could not be confirmed.",
      "error",
    );
  } finally {
    state.isBusy = false;
    updateButtons();
  }
}

elements.orderRequest.addEventListener("input", invalidatePreview);
elements.previewButton.addEventListener("click", previewOrder);
elements.confirmationInput.addEventListener("keydown", (event) => {
  if (event.key !== "Enter") {
    return;
  }
  event.preventDefault();
  void processConfirmation();
});
for (const locationInput of [elements.latitude, elements.longitude]) {
  locationInput.addEventListener("input", () => {
    setFeedback(elements.submissionFeedback, "");
  });
}
elements.addItemButton.addEventListener("click", () => {
  if (state.isBusy || !state.previewedRequest) {
    return;
  }
  state.items.push({ product: "", quantity: "", unit: "" });
  clearOrderDisplay();
  renderReviewItems();
  elements.reviewItems.querySelector("fieldset:last-of-type input")?.focus();
});
elements.submitButton.addEventListener("click", submitOrder);
elements.refreshTrackingButton.addEventListener("click", refreshTracking);
elements.audioButton.addEventListener("click", enableAudioAnnouncements);

renderReviewItems();
renderStoreOrders([]);
renderUnfulfilledItems([]);
updateButtons();
