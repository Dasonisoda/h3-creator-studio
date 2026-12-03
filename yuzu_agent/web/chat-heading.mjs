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
