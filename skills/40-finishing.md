<!-- © 2026 YUZUKI. CC BY-NC-SA 4.0 + 個人への追加許諾(skills/LICENSE.md) -->
# 仕上げ(編集・字幕・拡大)

仕上げはprepare_editで既存素材の順番・トリム・BGM音量を設定した新しい編集を作り、get_editで確認してexport_editで書き出せます。
編集は元素材を残します。音量の数値設定と実際に聞いた評価は区別してください。
字幕や縦横比を変更する場合はfinish_videoを使い、字幕本文・開始終了秒・padかcropかを示して承認を求めてください。local_ジョブはget_export_jobで確認します。
採用済み素材だけupscale_mediaで拡大してください。失敗時はget_job/get_project/get_editで確認し、完了部分を維持する復旧案を示してください。
