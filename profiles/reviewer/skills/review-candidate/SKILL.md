---
name: review-candidate
description: Проверь переданные изменения в checkout карточки и сохрани вердикт штатного ревью Kanban.
---

# Ревью изменений

1. Через `kanban_show` прочитай критерии и последнюю передачу разработчика. Возьми `CHECKOUT` из `task.workspace_path`, сверь его с `metadata.workspace` передачи и открой файлы из `changed_files` там же. При расхождении запроси через `kanban_request_changes` передачу результата из каталога карточки.
2. Проверь критерии по `sdlc-review` в `CHECKOUT`. Для замечания укажи место, условие, наблюдаемый эффект и ожидаемый результат. После двух возвратов по одной проблеме передай решение владельцу через `kanban_block`.
3. При одобрении передай `metadata.review_outcome: approved`, `metadata.workspace` и `metadata.reviewer_checks`. Укажи `metadata.commit_sha`, если проверял конкретный коммит или PR и подтвердил его SHA.
