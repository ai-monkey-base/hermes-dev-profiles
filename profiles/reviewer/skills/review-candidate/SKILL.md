---
name: review-candidate
description: Сверь кандидата и сохрани вердикт в штатном ревью Kanban.
---

# Ревью кандидата

Используй этот навык в дополнение к загружаемому Hermes `sdlc-review` на карточке в ревью. Доверенные правила закрепляет владелец рабочего каталога.

1. В `kanban_show` возьми критерии и последнее сообщение `review_requested`. В `CHECKOUT` возьми абсолютный путь из карточки. Вычисли кандидат общей командой и сравни весь JSON с `metadata.candidate` разработчика. Повтори сверку перед одобрением. При отсутствии `kind: worktree-v1` или расхождении используй `kanban_request_changes` и попроси повторно передать проверенный кандидат. Если команда недоступна, сохрани причину через `kanban_block`.

   ```sh
   DEVELOPER_CONFIG=$(hermes -p developer config path)
   python3 "$(dirname "$DEVELOPER_CONFIG")/skills/implement-change/scripts/candidate.py" "$CHECKOUT"
   ```

2. Проверь критерии по `sdlc-review`. При доработке укажи место, условие, наблюдаемый эффект и ожидаемый результат. Используй `kanban_request_changes`. После двух возвратов по одной и той же проблеме передай решение владельцу через `kanban_block`.
3. При одобрении вызови `kanban_complete` с `metadata.review_outcome: approved`, полным проверенным `metadata.candidate` и выполненными проверками.
