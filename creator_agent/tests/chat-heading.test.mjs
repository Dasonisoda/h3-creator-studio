import test from 'node:test';
import assert from 'node:assert/strict';
import {chatHeading, chatTitles} from '../yuzu_agent/web/chat-heading.mjs';

test('empty chat shows welcome heading', () => {
  assert.equal(chatHeading({title: '新しい会話', events: []}), '何をつくりましょう？');
});

test('existing conversation header follows latest user input without renaming history', () => {
  const chat = {title: '最近の画像を5枚見せてください', events: [
    {kind: 'user', text: '最近の画像を5枚見せてください'},
    {kind: 'assistant', text: '表示しました'},
    {kind: 'user', text: '目黒川の桜の画像を生成してください'},
    {kind: 'assistant', text: '生成を開始しました'},
    {kind: 'tool_result', text: '完了しました'},
  ]};
  assert.equal(chatHeading(chat), '目黒川の桜の画像を生成してください');
  assert.equal(chat.title, '最近の画像を5枚見せてください');
  assert.equal(chatHeading(JSON.parse(JSON.stringify(chat))), chatHeading(chat));
});

test('next user message updates heading, tool results never replace it', () => {
  const chat = {events: [{kind: 'user', text: '桜を生成'}]};
  assert.equal(chatHeading(chat), '桜を生成');
  chat.events.push({kind: 'user', text: '夕暮れにしてください'}, {kind: 'tool_result', text: '完了'});
  assert.equal(chatHeading(chat), '夕暮れにしてください');
});

test('legacy title fallback and blank events are safe', () => {
  assert.equal(chatHeading({title: '保存済みタイトル'}), '保存済みタイトル');
  assert.equal(chatHeading({events: [{kind: 'user', text: '有効な入力'}, {kind: 'user', text: '  '}]}), '有効な入力');
});

test('header shows the same title as the chat list, and the latest request only when it differs', () => {
  const chat = {title: '深い渓谷の絵', events: [
    {kind: 'user', text: '深い渓谷の絵'}, {kind: 'assistant', text: '作ります'},
    {kind: 'user', text: '小さな赤いリンゴを一つ描いて'}]};
  assert.deepEqual(chatTitles(chat), {title: '深い渓谷の絵', latest: '小さな赤いリンゴを一つ描いて'});
  assert.deepEqual(chatTitles({title: '深い渓谷の絵', events: [{kind: 'user', text: '深い渓谷の絵'}]}), {title: '深い渓谷の絵', latest: null});
  assert.deepEqual(chatTitles({title: '新しい会話', events: []}), {title: '何をつくりましょう？', latest: null});
  const long = 'あ'.repeat(60);         // 題は最初の依頼の先頭 40 文字。同じ依頼なら添えない
  assert.equal(chatTitles({title: 'あ'.repeat(40), events: [{kind: 'user', text: long}]}).latest, null);
});
