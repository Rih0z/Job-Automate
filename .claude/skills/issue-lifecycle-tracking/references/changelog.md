# issue-lifecycle-tracking の更新履歴

- 1.11.1 (2026-12-17): parallel-work.md の手順 4・5 を直した。反映は組の終わりに起点が対象ごとに順に行うと主語を明記し、終えた時の表の直しを「自分の行だけ」から長期計画の決まりどおり（順位を詰めて写しも直すなら含める）に改めた（矛盾の確認で KH-0016 との食い違いが見つかったため）。
- 1.11.0 (2026-12-17): references/parallel-work.md を足した（CR-185）。長期計画に担当（変えるファイルの範囲の名前）を付け、担当が重ならず先行課題が終わった課題の組を別のエージェントに並行して進めさせる手順。担当の表が無い repo では使わない。
- 1.10.1 (2026-12-17): references/related-practices.md の起票の条件を、loop_policy の R5 の置き換え（CR-180）に合わせて「R5 の (3) に当たる時」に直した。
- 1.10.0 (2026-12-10): 棚卸しの節に「作業の完了時に、長期計画と新しい issue の位置を見直す」を足した（KH-0028）。課題の順番の正本がある repo では、イテレーション完了時に、その作業で起票した issue ごとに既定の位置のままでよいかを基準の表で決めて正本を直し、作業の結果で正本が実態とずれたら直し、完了報告に issue ごとの結果を 1 行で書く。正本が無い repo では行わない。script は変えていない
- 1.9.0 (2026-12-03): 設定に `acceptance_heading: null`・`check_related_shape: false`・`check_json_acceptance: false` を足し、1.8.0 の check-new の検査（md の合格の条件・関連の値の形と指す先・JSON の acceptance）を外せるようにした（CR-102）。移植先が今の課題の書き方のまま今の版を写せるようにするため。`check_related_shape: false` の時の md の関連は 1.8.0 より前の判定（値がパス・課題の id の形か「なし…確認済み」か）に戻る。外した側の合格の条件は triage の欄の欠けにも数えない。キーが無い時は今どおり全部検査する
- 1.8.0 (2026-12-01): 課題に合格の条件と関連の相対パスを書く決まりを足した（CR-96・KH-0018）。`check-new` が、新しい課題の合格の条件（md は `## 合格の条件` の節、JSON は `acceptance`）の欠けと、関連の値が相対パスでない・index に無い・id が無いことを止め、入力から取った値を無害にして出すようにした。`triage` の「欄の欠け」に合格の条件を足した。`request` が `related` の出力と同じ `<パス>#<id>` を受け付けるようにした（CR-62）。設定に任意の `acceptance_heading` と source の `acceptance` を足した。移植先では、再同期の後に新しい課題で check-new が止まり始める（既存の課題は止めない）
- 1.7.0 (2026-11-30): references/related-practices.md の「決まった回数（既定 3 回）続けて FAIL したら起票」を、共通の規則（loop_policy）の見直しの後も収束しない時に起票する形にした（CR-81 の段 2）
- 1.6.0 (2026-11-12): 公式ベストプラクティス（skills / authoring）に合わせて SKILL.md を整理した。script の呼び出しを `${CLAUDE_SKILL_DIR}` にし、「してはいけないこと」を状態遷移の直後へ移し、同じ規則の重複をまとめ、重複の取り下げの既定を `merge` に揃え、「Issue」の表記を「issue」に、md の相互リンクを本文の「関連:」欄に揃えた。数値目標と連続 FAIL の節を `references/related-practices.md` へ、更新履歴をこのファイルへ移した。棚卸しに再実行のループを、CLAUDE.md から移した discovery-log の見返しの手順を「作業中に別件に気づいた時」節に足した。script は、stage した台帳を読めない時・base の台帳を読めない時（JSON 不正・UTF-8 でない・ファイルを開けない）に `check-new`・`request` が exit 2 で止まるようにし、BOM 付きの台帳を読み書きできるようにし、想定外の例外を exit 2 にし、`..` を含む前提のパスを「前提のパスが不正」として出すようにした。既定値の根拠を `--help` に書いた
- 1.5.0 (2026-11-12): 棚卸しの `issue_tracker.py triage`（読み取り専用。優先度順・前提が崩れた候補・確認が古い・欄の欠け・重複の候補）と、任意の欄 `priority` / `reviewed` / `premise` / `resolution` / `superseded_by`、JSON の終端 `obsolete` を足した。withdrawn の理由に「前提が変わった」を足した。起票時に前提のファイルを `premise` か本文のパスで書く
- 1.4.0 (2026-11-11): 起票の前に関連 issue を確かめる `scripts/issue_tracker.py`（related / request / merge / check-new。設定 `.claude/issue-tracker.json`、試験 `scripts/test_issue_tracker.py`）と、「関連:」欄・「## 利用者の要望」節を足した。close・取り下げ・統合の最後に handoff の `release` を入れた。設定の書き方 `references/issue-tracker-config.md`、hook が無い時の手順、「してはいけないこと」の節を足した
- 1.3.1 (2026-10-30): closed 後の再現は新規起票に統一、取り下げ専用の終端 `withdrawn/` を追加（検証記録は不要）
- 1.3.0 (2026-10-30): repo 固有の依存を「前提と代替」の表に集約し最小動作の手順を追加、open から closed への直行不可を明記、エラー対処を表に拡充
- 1.2.0 (2026-10-30): description を用途・トリガー・使わない場面に絞った。repo 固有のパスの読み替え方、close と検証 FAIL と重複起票の例を追加
- 1.1.0 (日付は未記録): 前提節、応答形式、本文テンプレート（references/）を追加
- 初版 (2026-09-03): 実運用プロジェクトでの知見を一般化して追加
