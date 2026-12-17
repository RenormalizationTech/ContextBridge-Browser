// Retain only inactive conversations here. Map order is least recently used first.
const maxChats = 5;
const maxConnections = 3;
const idleMs = 15 * 60 * 1000;

export class TabChats {
  parked = new Map();
  timers = new Map();

  constructor(onExpire) {
    this.onExpire = onExpire;
  }

  // Call before starting a turn or removing its connection.
  stopTimer(connection) {
    clearTimeout(this.timers.get(connection));
    this.timers.delete(connection);
  }

  idle(connection) {
    this.stopTimer(connection);
    this.timers.set(connection, setTimeout(() => {
      this.onExpire(connection);
      this.close(connection);
    }, idleMs));
  }

  disconnected(connection) {
    this.stopTimer(connection);
    for (const chat of this.parked.values()) {
      if (chat.port === connection) chat.port = undefined;
    }
  }

  close(connection) {
    if (!connection) return;
    this.disconnected(connection);
    connection.disconnect();
  }

  drop(id) {
    const chat = this.parked.get(id);
    this.parked.delete(id);
    this.close(chat?.port);
  }

  // An edit uses its own temporary connection alongside the current Ask port.
  reserve(activeConnections) {
    const live = [...this.parked.values()].filter(chat => chat.port);
    while (live.length && live.length + activeConnections >= maxConnections) this.close(live.shift().port);
  }

  limit(activeChats) {
    while (this.parked.size + activeChats > maxChats) this.drop(this.parked.keys().next().value);
  }

  park(chat) {
    // A switch during request preparation can leave the previous Ask paused.
    if (chat.port && !this.timers.has(chat.port)) this.idle(chat.port);
    this.drop(chat.scope.tabId);
    this.parked.set(chat.scope.tabId, chat);
    this.limit(0);
  }

  take(id, key) {
    const chat = this.parked.get(id);
    if (chat && chat.scope.key !== key) {
      this.drop(id);
      return;
    }
    this.parked.delete(id);
    return chat;
  }
}
