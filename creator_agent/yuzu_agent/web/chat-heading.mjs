// Derive the header from persisted history, including chats created before this change.
export function chatHeading(chat) {
  const events = chat.events || [];
  for (let i = events.length - 1; i >= 0; i--) {
    if (events[i].kind === 'user' && typeof events[i].text === 'string' && events[i].text.trim()) {
      return events[i].text.trim();
    }
  }
  return chat.title && chat.title !== '新しい会話' ? chat.title : '何をつくりましょう？';
}

// 見出しは左のリストと同じ会話の題(最初の依頼から付き、変わらない)。最後の依頼が最初の依頼と違えば、見出しの下に小さく添える
// (2026-12-04: 見出しが最後の依頼、リストが最初の依頼で、別の会話を開いているように見えた)。
export function chatTitles(chat) {
  const users = (chat.events || []).filter(e => e.kind === 'user' && typeof e.text === 'string' && e.text.trim()).map(e => e.text.trim());
  const title = chat.title && chat.title !== '新しい会話' ? chat.title : (users[0] || '何をつくりましょう？');
  const latest = users.length > 1 && users[users.length - 1] !== users[0] ? users[users.length - 1] : null;
  return {title, latest};
}
