"use strict";

const elements = {
  storeSelect: document.getElementById("store-select"),
  refreshButton: document.getElementById("refresh-orders"),
  feedback: document.getElementById("page-feedback"),
  orders: document.getElementById("store-orders"),
};

const state = {
  stores: [],
  orders: [],
  isBusy: false,
};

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

function setFeedback(message, kind = "info") {
  elements.feedback.textContent = message;
  elements.feedback.dataset.kind = kind;
  elements.feedback.hidden = message.length === 0;
}

function showEmptyState(message) {
  const emptyState = makeElement("div", "empty-state");
  emptyState.append(makeElement("p", "", message));
  elements.orders.replaceChildren(emptyState);
}

function setBusy(isBusy) {
  state.isBusy = isBusy;
  elements.storeSelect.disabled = isBusy || state.stores.length === 0;
  elements.refreshButton.disabled =
    isBusy || elements.storeSelect.value.length === 0;
  for (const button of elements.orders.querySelectorAll("button")) {
    button.disabled = isBusy;
  }
}

function formatStatus(status) {
  return String(status).replaceAll("_", " ");
}

function formatItem(item) {
  if (!item || typeof item !== "object") {
    return "Item details unavailable";
  }
  return `${item.quantity} ${item.unit} ${item.product}`;
}

function apiErrorMessage(status, payload) {
  if (status === 404) {
    return "The selected store or order could not be found. Refresh the page and try again.";
  }
  if (status === 409) {
    return payload && typeof payload.detail === "string"
      ? payload.detail
      : "This order has changed or cannot make that transition.";
  }
  if (status >= 500) {
    return "LocalVoice is temporarily unavailable. Please try again.";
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
    throw new Error("Could not reach LocalVoice. Check your connection and retry.");
  }

  let payload = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  if (!response.ok) {
    throw new Error(apiErrorMessage(response.status, payload));
  }
  return payload;
}

function actionButton(label, action, storeOrderId) {
  const button = makeElement("button", "button button-secondary", label);
  button.type = "button";
  button.addEventListener("click", () => {
    updateOrder(storeOrderId, action);
  });
  return button;
}

function renderOrders() {
  if (state.orders.length === 0) {
    showEmptyState("There are no pending or active orders for this store.");
    return;
  }

  const cards = state.orders.map((order) => {
    const card = makeElement("article", "order-card");
    const heading = makeElement("div", "order-card-heading");
    const identity = makeElement("div", "");
    identity.append(
      makeElement(
        "h3",
        "order-reference",
        `Customer order ${order.customer_order_id}`,
      ),
      makeElement("p", "order-id", `Store order ${order.store_order_id}`),
    );
    heading.append(
      identity,
      makeElement("span", "status-chip", formatStatus(order.status)),
    );
    card.append(
      heading,
      makeElement(
        "p",
        "parent-status",
        `Overall order: ${formatStatus(order.customer_order_status)}`,
      ),
    );

    const itemList = makeElement("ul", "item-list");
    for (const assignedLine of order.assigned_items || []) {
      itemList.append(makeElement("li", "", formatItem(assignedLine.item)));
    }
    card.append(itemList);

    const actions = makeElement("div", "order-actions");
    if (order.status === "pending_acceptance") {
      actions.append(
        actionButton("Accept", "accept", order.store_order_id),
        actionButton("Reject", "reject", order.store_order_id),
      );
    } else if (order.status === "accepted") {
      actions.append(
        actionButton(
          "Start preparing",
          "preparing",
          order.store_order_id,
        ),
      );
    } else if (order.status === "preparing") {
      actions.append(
        actionButton(
          "Mark ready for pickup",
          "ready-for-pickup",
          order.store_order_id,
        ),
      );
    }
    if (actions.childElementCount > 0) {
      card.append(actions);
    }
    return card;
  });

  elements.orders.replaceChildren(...cards);
}

async function loadStoreOrders() {
  const storeId = elements.storeSelect.value;
  if (!storeId) {
    state.orders = [];
    showEmptyState("Choose a store to view its pending and active orders.");
    return;
  }

  setBusy(true);
  setFeedback("Loading store orders…");
  try {
    const orders = await requestJson(
      `/shopkeeper/stores/${encodeURIComponent(storeId)}/orders`,
    );
    if (!Array.isArray(orders)) {
      throw new Error("The store order response could not be read.");
    }
    state.orders = orders;
    renderOrders();
    setFeedback(
      `${orders.length} pending or active ${
        orders.length === 1 ? "order" : "orders"
      } loaded.`,
      "success",
    );
  } catch (error) {
    state.orders = [];
    showEmptyState("Store orders could not be loaded.");
    setFeedback(
      error instanceof Error ? error.message : "Store orders could not be loaded.",
      "error",
    );
  } finally {
    setBusy(false);
  }
}

async function updateOrder(storeOrderId, action) {
  if (state.isBusy) {
    return;
  }
  const storeId = elements.storeSelect.value;
  if (!storeId) {
    return;
  }

  setBusy(true);
  setFeedback("Updating the store order…");
  try {
    await requestJson(
      `/shopkeeper/stores/${encodeURIComponent(storeId)}/orders/${encodeURIComponent(
        storeOrderId,
      )}/${action}`,
      { method: "POST" },
    );
    const orders = await requestJson(
      `/shopkeeper/stores/${encodeURIComponent(storeId)}/orders`,
    );
    if (!Array.isArray(orders)) {
      throw new Error("The refreshed order list could not be read.");
    }
    state.orders = orders;
    renderOrders();
    setFeedback("Order updated and the list refreshed.", "success");
  } catch (error) {
    setFeedback(
      error instanceof Error ? error.message : "The order could not be updated.",
      "error",
    );
  } finally {
    setBusy(false);
  }
}

async function loadStores() {
  setBusy(true);
  setFeedback("Loading demo stores…");
  try {
    const stores = await requestJson("/shopkeeper/stores");
    if (!Array.isArray(stores)) {
      throw new Error("The demo store list could not be read.");
    }
    state.stores = stores;

    const placeholder = makeElement("option", "", "Choose a store");
    placeholder.value = "";
    const options = stores.map((store) => {
      const option = makeElement("option", "", store.name);
      option.value = store.store_id;
      return option;
    });
    elements.storeSelect.replaceChildren(placeholder, ...options);
    elements.storeSelect.disabled = stores.length === 0;

    if (stores.length === 0) {
      showEmptyState("No active demo stores are available.");
      setFeedback("No active demo stores are available.", "error");
      return;
    }
    elements.storeSelect.value = stores[0].store_id;
    setFeedback("");
  } catch (error) {
    state.stores = [];
    const option = makeElement("option", "", "Stores could not be loaded");
    option.value = "";
    elements.storeSelect.replaceChildren(option);
    showEmptyState("Refresh the page to try loading demo stores again.");
    setFeedback(
      error instanceof Error ? error.message : "Demo stores could not be loaded.",
      "error",
    );
  } finally {
    setBusy(false);
  }

  if (state.stores.length > 0) {
    await loadStoreOrders();
  }
}

elements.storeSelect.addEventListener("change", loadStoreOrders);
elements.refreshButton.addEventListener("click", loadStoreOrders);
loadStores();
