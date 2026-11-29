// SpecKit 016: shared renderer for anonymous discussion cards.
// Teacher preview and the student wall use this same function, so the
// preview shows exactly what students see. All text goes through textContent.
(function () {
  function textLine(tag, className, text) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    element.textContent = text;
    return element;
  }

  window.renderDiscussionContent = function (container, content) {
    container.replaceChildren();
    if (!content) return;
    container.append(textLine('h3', 'discussion-question', '題號 ' + content.display_number));
    if (content.question_text) container.append(textLine('p', 'discussion-text', content.question_text));
    const labels = (content.items || []).map(function (item) { return item.label; }).filter(Boolean);
    if (labels.length) container.append(textLine('p', 'discussion-items', '小題：' + labels.join('、')));
    const cards = document.createElement('div');
    cards.className = 'discussion-cards';
    for (const card of content.cards || []) {
      const article = document.createElement('article');
      article.className = 'discussion-card';
      article.append(textLine('h4', '', card.label));
      for (const answer of card.answers || []) {
        article.append(textLine('p', 'discussion-text', (answer.label ? answer.label + ' ' : '') + answer.text));
      }
      cards.append(article);
    }
    container.append(cards);
  };
})();
