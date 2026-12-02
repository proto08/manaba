# manaba

manaba.jpのmcp
scraperのコアのみ実装
取得しかできません


## usage

```bash
cp .env.example .env
uv run --env-file .env manaba                    # コース一覧と未提出課題
uv run --env-file .env manaba courses --term autumn  # 秋学期のコース(spring で春)
uv run --env-file .env manaba course 123         # コース詳細
uv run --env-file .env manaba quizzes 123        # 小テスト一覧
uv run --env-file .env manaba quiz course_123_query_456
uv run --env-file .env manaba contents 123       # コンテンツ一覧
uv run --env-file .env manaba page page_456c123  # 本文
uv run --env-file .env manaba projects 123       # プロジェクト一覧
uv run --env-file .env manaba news 123           # コースニュース一覧
uv run --env-file .env manaba grades 123         # 成績一覧
uv run --env-file .env manaba reports 123        # レポート一覧
uv run --env-file .env manaba report course_123_report_456
uv run --env-file .env manaba surveys 123        # アンケート一覧
uv run --env-file .env manaba survey course_123_survey_456
uv run --env-file .env manaba article course_123_news_456  # 本文
```
