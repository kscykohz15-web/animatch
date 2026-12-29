# -*- coding: utf-8 -*-
u"""掲示板を出す前に、決めごとを全部きかいで確かめる。

    python 仕上げ.py            … 確かめて、通ったら board.html まで作る
    python 仕上げ.py --shirabe  … 確かめるだけ（board.html は作らない）

見るもの（どれか1つでも落ちたら board.html は作らない）

  ① 台本の組     字幕用と読み上げ用で、段落の数と文の数が同じか
  ② 尺           8分以上あるか（ミッドロール広告の条件・6.46字/秒）
  ③ 章           画面表示.txt の章キーワードが、本当に字幕に当たるか
  ④ 画像プラン   タグの綴り・話数フォルダ・死んだキーワード・当たる割合
  ⑤ 配り忘れ     共通の設定が、どの動画のパックにも入るか
  ⑥ 空まわり     本体を小さな材料で本当に走らせる
  ⑦ 二重定義     同じ名前を2回定義していないか
  ⑧ パック版     パック版が掲示板の版と合っているか
  ⑨ 演出         本人の編集のクセに合っているか
  ⑩ 折り返し     字幕が言葉の途中で折り返していないか
  ⑪ menu.ps1     PowerShell で本当に読めるか
  ⑫ BOM          台本の先頭に見えない文字が付いていないか
  ⑬ 章カード     タイトルが右半分に収まるか
  ⑭ 作り直し     決め方を直したら、割り当て表が作り直されるか
  ⑮ 人物ルール   条件が、本当に出てくるタグかどうか
  ⑯ 音ズレ       字幕と声がずれていないか（材料を作って実測）
  ⑰ 絵の直し     数字ひとつで絵を入れ替える仕組みが働くか
  ⑱ パック       道具が4か所ぜんぶに入っているか
  ⑲ 絵と字幕     同じコマで切り替わるか（コマを数えて実証）
  ⑳ 文脈         本人の直し(29〜37番)を、機械だけで再現できるか
  ㉑ 実測の道具   ずれ実測.py が、ずれのある材料でも最後まで走るか

これを通さずに掲示板を出さないこと。
「老デウス以外のパックに設定が1つも入っていなかった」のは、
ここを機械で見ていなかったからです。
"""
import hashlib
import io, os, re, shutil, subprocess, sys

def sagasu():
    u"""作業場所（scratchpad）を探す。

    このファイルは2か所に置いてある。
      ・scratchpad の直下  … ふだん動かすのはこっち
      ・リポジトリ直下      … scratchpad が消えても残るように
    どちらから呼ばれても動くように、scratchpad を探しに行く。

    ■ video/ が無くても作業場所と認める（2026-10-18）

    前は「video/ がある所」だけを作業場所と見ていた。
    ところが道具は repo_wo_utsusu で**これから写す**ので、
    1回目は video/ が無い。コンテナが作り直されて /tmp が消えたとき、
    それで「作業場所が見つかりません」と止まった（実際に止まった）。
    **鍵と鍵穴が入れちがっていた。** video/ は作れるので、無くてもよい。
    """
    import glob
    koko = os.path.dirname(os.path.abspath(__file__))
    tate = []
    for c in (os.path.join(koko, "scratchpad"),
              os.environ.get("CLAUDE_SCRATCHPAD", "")):
        if c and os.path.isdir(c):
            tate.append(c)
    tate += sorted(glob.glob("/tmp/claude-*/*animatch*/*/scratchpad"))
    # video/ があるものを先に。無ければ、ある作業場所の先頭を使って作る。
    for c in tate:
        if os.path.isdir(os.path.join(c, "video")):
            return os.path.dirname(c.rstrip(os.sep)), c
    for c in tate:
        os.makedirs(os.path.join(c, "video"))
        print(u"作業場所に video/ がなかったので作りました: %s" % c)
        return os.path.dirname(c.rstrip(os.sep)), c
    print(u"[中断] 作業場所(scratchpad)が見つかりません。")
    print(u"       CLAUDE_SCRATCHPAD にその場所を入れて、もう一度実行してください。")
    sys.exit(1)


HERE, B = sagasu()          # HERE=scratchpad の親（build.py がある所） B=scratchpad
V = os.path.join(B, "video")
sys.path.insert(0, V)


def keijiban():
    u"""**出す物そのもの**を返す。無ければ board.src.html に落ちる。（2026-10-15）

    ここは2回誤診している。

      ・2026-10-08 「置き場所.txt がZIPに1か所しか無い」→ 公開中の掲示板には
        2か所ちゃんと入っていた。**scratchpad の board.src.html が遅れていただけ。**
      ・2026-10-11 (v154) 同じことがまた起きた。

    board.src.html は git に入れていないので、別のセッションが直しても
    こちらには来ない。**そして出しているのは board.src.html ではない。**
    いまの渡し方は「公開中の掲示板を読んで、中身だけ差し替える」なので、
    検査するべきは**公開中のものの控え**である。

    だから `公開中の掲示板.html` があればそれを見る。
    どちらを見たかは必ず名前で出す（黙って切りかえると、また誤診する）。
    """
    ima = os.path.join(HERE, u"公開中の掲示板.html")
    if os.path.exists(ima):
        return ima, u"公開中の掲示板.html（出す物そのもの）"
    # ■ board.src.html は git に入った（2026-10-18）
    #
    # 「git に入れていないので別のセッションの直しが来ない」が元の弱点で、
    # そこは別のセッションが .claude/video/ に入れて解いてくれた。
    # **作業場所(/tmp)は消えるが、リポジトリは消えない。**
    # コンテナが作り直されて /tmp が空になったとき、
    # ここが作業場所しか見ていなくて落ちた（実際に落ちた）。
    koko = os.path.dirname(os.path.abspath(__file__))
    repo = os.path.join(koko, ".claude", "video", "board.src.html")
    if os.path.exists(repo):
        return repo, u".claude/video/board.src.html（git のもの）"
    furui = os.path.join(HERE, "board.src.html")
    if os.path.exists(furui):
        return furui, u"board.src.html（**古いかもしれません**）"
    return None, u"（掲示板の控えがありません）"


def repo_wo_utsusu():
    u"""**リポジトリの道具を、検査する場所へ写してから測る。**（2026-10-15）

    ここが抜けていた。道具は2か所にある。

        リポジトリ  .claude/video/     … git に入る。本人に届くのはこちら
        作業場所    scratchpad/video/  … 台本や画像があるので、検査はここで動く

    検査は作業場所のほうを動かす。**写していなければ、古い道具を測る。**
    実際に、作業場所の make_slideshow.py は 10月11日のもので止まっていて、
    v155〜v158 の4版ぶん、**直したはずのコードを1度も測っていなかった。**
    （どの版の控えとも md5 が合わないことで分かった）

    同じ形の事故を、この一月で3回やっている。
      ・メニューの 2 が Prepare を呼ばず、道具が本人のパソコンで入れ替わらなかった
      ・掲示板の board.src.html が古く、出す物と検査する物が違っていた
      ・そして今回、検査する物そのものが古かった

    **見ていない所は必ず壊れる。** だから毎回ここで写し、
    写したものを名前で出す。黙って写すと、また気づけない。
    """
    import glob as _g
    import shutil as _sh
    koko = os.path.dirname(os.path.abspath(__file__))
    moto = os.path.join(koko, ".claude", "video")
    if not os.path.isdir(moto):
        print(u"[中断] リポジトリの .claude/video が見つかりません: %s" % moto)
        print(u"       仕上げ.py は**リポジトリ直下**から動かしてください。")
        print(u"       （scratchpad 側の控えから動かすと、古い道具を測ります）")
        sys.exit(1)
    kaeta = []
    # ■ .js と .html も写す（2026-10-18）
    #
    # ここが .py/.txt/.tsv だけだったので、
    #   ⑪ menu_dump.js が無い  → 「menu.ps1 を取り出せませんでした」
    #   ⑱ board.src.html が無い → 「見ていません」で素通り
    # になっていた。**どちらもリポジトリには有る。**写していないだけ。
    # ⑱ は「パックに何か足したら必ず2か所に足す」を見張る検査なので、
    # ここが素通りすると、足し忘れたまま出すことになる。
    for f in sorted(os.listdir(moto)):
        if not f.endswith((".py", ".txt", ".tsv", ".js", ".html")):
            continue
        a, b = os.path.join(moto, f), os.path.join(V, f)
        try:
            onaji = (os.path.exists(b)
                     and open(a, "rb").read() == open(b, "rb").read())
        except Exception:
            onaji = False
        if not onaji:
            _sh.copy2(a, b)
            kaeta.append(f)
    for d in _g.glob(os.path.join(V, "__pycache__")):
        _sh.rmtree(d, ignore_errors=True)
    print(u"リポジトリの道具を検査する場所へ写しました: %d個が古かった%s"
          % (len(kaeta), (u"（" + u" / ".join(kaeta[:10]) + u"）") if kaeta else u""))


def hitotsu_dake():
    u"""**この検査を2つ同時に走らせない。**（2026-11-05）

    一度やった。1本目がまだ走っているのに2本目を出し、
    途中で1本目を止めた。2つとも同じ作業場所に材料を作るので、
    ⑯ の音ズレが **merged.wav と正解表を取り違えて** 2.47秒のずれを出した。
    単独で測り直すと 0.84秒（合格の線は 1.30秒）で、**嘘のずれ**だった。

    音ズレは v169 で消えたものなので（メモリ86節）、
    ここで嘘が出ると「壊れた」と誤診して、直っているものを触ってしまう。
    **だから機械で止める。**

    鍵は作業場所に置く。中に書いた番号のものが本当に生きているかを見るので、
    前の回が落ちたまま残っていても次は動く。
    """
    kagi = os.path.join(B, u".仕上げ中.txt")
    if os.path.exists(kagi):
        try:
            furui = int(io.open(kagi, encoding="utf-8").read().strip())
        except Exception:
            furui = 0
        ikiteru = False
        if furui > 0:
            try:
                os.kill(furui, 0)
                ikiteru = True
            except OSError:
                ikiteru = False
        if ikiteru:
            print(u"[中断] 仕上げ.py が番号 %d でもう走っています。"
                  u"**2つ同時に走らせないこと。**" % furui)
            print(u"   同じ作業場所に材料を作るので、⑯ の音ズレが"
                  u"嘘のずれを出します（2026-11-05 に実際に出た）。")
            print(u"   終わるのを待つか、その番号を止めてから、もう一度。")
            sys.exit(2)
        print(u"（前の回の鍵が残っていました。番号 %d はもう居ないので進みます）"
              % furui)
    io.open(kagi, "w", encoding="utf-8").write(u"%d" % os.getpid())
    import atexit
    atexit.register(lambda: os.path.exists(kagi) and os.remove(kagi))


hitotsu_dake()
repo_wo_utsusu()

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

YOMI_SOKUDO = 6.46          # 実測の読み上げ速度（字/秒）
SAITAN_BYO = 8 * 60         # ミッドロール広告に必要な尺

# ■ どの動画があるかは、ここには書きません（2026-10-07）
#
# 前はこのファイルに2つ（DAIHON と DOUGA）、全部しらべる.py に1つ、
# プラン全部作る.py に1つ、同じ一覧が4か所ありました。
# 1本足すとどこかを必ず忘れるので、video/動画一覧.txt に1か所だけ置いています。
import 動画一覧 as _D
_DOUGA = _D.yomu()
DAIHON = [(v.namae, v.sub_rel, v.tts_rel) for v in _DOUGA]
DOUGA = [v.shirushi for v in _DOUGA]
NAMAE = dict((v.shirushi, v.namae) for v in _DOUGA)

# パックに必ず入っていないといけないもの
KYOTSU = [u"画像カタログ.txt", u"話数マップ.txt", u"タグ一覧.txt", u"企画と台本の型.txt",
          u"台本の知恵.txt", u"紹介の型.txt", u"読み辞書.txt", u"人物ルール.txt",
          u"演出.txt", u"見た目.txt", u"著作権.txt"]

warui = []
# 止めないが、必ず知らせる宿題（作りかけの機能など）
SHUKUDAI = []


def midashi(n, t):
    print(u"\n── %s %s " % (n, t) + u"─" * max(0, 46 - len(t)))


def dan_of(p):
    return [x.strip() for x in io.open(p, encoding="utf-8-sig").read()
            .replace("\r\n", "\n").split("\n") if x.strip()]


def mmss(t):
    return u"%d:%02d" % (int(t) // 60, int(t) % 60)


# ■ まだ台本が無い動画は、できてから見る（2026-10-08）
#
# 動画一覧.txt に先に行を足して、台本はこれから書く ── という途中の状態がある。
# それを「字幕用がありません」で落とすと、
# **すでに出来ている8本ぶんの掲示板まで出せなくなる。**
# 実際にそれで止まり、本人にパックを届けられなかった。
#
# 線をゆるめたのではない。**無いものは検査しようがない**というだけ。
# 黙って飛ばすと事故になるので、必ず名前を並べて知らせる。
# 片方だけある（字幕用はあるのに読み上げ用が無い）のは作りかけの事故なので落とす。
MIKANSEI = []
_DAIHON2 = []
for (nm, sub, tts) in DAIHON:
    a1 = os.path.exists(os.path.join(B, sub))
    b1 = os.path.exists(os.path.join(B, tts))
    if not a1 and not b1:
        MIKANSEI.append(nm)
    else:
        _DAIHON2.append((nm, sub, tts))
if MIKANSEI:
    print(u"… まだ台本が無いので、この %d本は検査しません: %s"
          % (len(MIKANSEI), u" / ".join(MIKANSEI)))
    print(u"   （動画一覧.txt には登録済み。台本ができたら自動で検査に入ります）")
DAIHON = _DAIHON2
DOUGA = [d for d in DOUGA if NAMAE.get(d) not in MIKANSEI]

# ── ① 台本の組 ───────────────────────────────────────
midashi(u"①", u"台本の組（動画一覧.txt の %d本）" % len(DAIHON))
for (nm, sub, tts) in DAIHON:
    ps, pt = os.path.join(B, sub), os.path.join(B, tts)
    if not os.path.exists(ps):
        warui.append(u"%s の字幕用がありません（読み上げ用はあります）" % nm)
        print(u"× %-6s 字幕用がありません（読み上げ用はあります）" % nm)
        continue
    if not os.path.exists(pt):
        warui.append(u"%s の読み上げ用がありません（字幕用はあります）" % nm)
        print(u"× %-6s 読み上げ用がありません（字幕用はあります）" % nm)
        continue
    ds, dt = dan_of(ps), dan_of(pt)
    ks = sum(u"".join(ds).count(c) for c in u"。！？")
    kt = sum(u"".join(dt).count(c) for c in u"。！？")
    komatta = []
    if len(ds) != len(dt):
        komatta.append(u"段落 %d↔%d" % (len(ds), len(dt)))
    if ks != kt:
        komatta.append(u"文 %d↔%d" % (ks, kt))
    if komatta:
        warui.append(u"%s の台本の組が合っていません（%s）" % (nm, u" / ".join(komatta)))
    print(u"%s %-6s 段落%3d 文%3d  %s"
          % (u"×" if komatta else u"○", nm, len(ds), ks,
             u" / ".join(komatta) if komatta else u""))

# ── ② 尺 ────────────────────────────────────────────
midashi(u"②", u"尺（8分以上・6.46字/秒）")
for (nm, sub, _t) in DAIHON:
    p = os.path.join(B, sub)
    if not os.path.exists(p):
        continue
    n = len(u"".join(dan_of(p)))
    byo = n / YOMI_SOKUDO
    ok = byo >= SAITAN_BYO
    if not ok:
        warui.append(u"%s が8分に足りません（%s）" % (nm, mmss(byo)))
    print(u"%s %-6s %5d字 → %s" % (u"○" if ok else u"×", nm, n, mmss(byo)))

# ── ③ 章 ────────────────────────────────────────────
midashi(u"③", u"章のキーワードが字幕に当たるか")
r = subprocess.run([sys.executable, os.path.join(V, u"全部しらべる.py")],
                   cwd=V, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                   env=dict(os.environ, PYTHONIOENCODING="utf-8"))
print(r.stdout.decode("utf-8", "replace").rstrip())
if r.returncode != 0:
    warui.append(u"章のキーワードに当たらないものがあります")

# ── ④ 画像プラン ────────────────────────────────────
midashi(u"④", u"画像プラン（作り直して確かめる）")
r = subprocess.run([sys.executable, os.path.join(V, u"プラン全部作る.py")],
                   cwd=V, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                   env=dict(os.environ, PYTHONIOENCODING="utf-8"))
print(r.stdout.decode("utf-8", "replace").rstrip())
if r.returncode != 0:
    warui.append(u"画像プランに問題があります")
else:
    # もう一度まわして、同じものができること。
    # 「手で選んだ絵」の枠が、作り直すたびに 4行→8行→12行 と
    # 太っていったことがある。1回だけでは気づけない。
    import hashlib as _h
    def _yubi():
        d = {}
        for f in sorted(os.listdir(V)):
            if f.startswith(u"画像プラン_") and f.endswith(u".txt"):
                d[f] = _h.md5(io.open(os.path.join(V, f), "rb").read()).hexdigest()
        return d
    mae = _yubi()
    subprocess.run([sys.executable, os.path.join(V, u"プラン全部作る.py")],
                   cwd=V, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                   env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    chigau = [f for f, v in _yubi().items() if mae.get(f) != v]
    if chigau:
        warui.append(u"作り直すたびに画像プランが変わります: " + u" ".join(chigau))
        print(u"× 2回作ると中身が変わります: " + u" ".join(chigau))
    else:
        print(u"○ もう一度作っても同じものができます（枠が太りません）")

# ── ⑤ 配り忘れ ──────────────────────────────────────
midashi(u"⑤", u"共通の設定が、どの動画のパックにも入るか")
_kp, _kna = keijiban()
print(u"掲示板として見るもの: " + _kna)
if _kp is None:
    # 見られないものを「落ちた」とは言わない。**見ていない**と言う。
    SHUKUDAI.append(u"掲示板の控えが無いので ⑤⑧⑪ は見ていません")
    print(u"… 掲示板の控えが無いので、⑤⑧⑪ は飛ばします")
    src = u""
else:
    src = io.open(_kp, encoding="utf-8").read()
# ZIPを作るところは2か所ある（制作パック と 台本保存/音声生成/動画化）。
# 「1か所でも呼んでいればよい」にすると、片方だけ直したのを見逃す。
# 効果音フォルダも miru_kekka.py も、それで消えた。
yobi = len(re.findall(r"^\s*pushKyotsu\(entries\);", src, re.M))
if yobi < 2:
    warui.append(u"pushKyotsu を呼んでいるのが %d か所しかありません（2か所必要）" % yobi)
    print(u"× ZIPを作る2か所のうち %d か所しか共通を入れていません" % yobi)
else:
    print(u"○ ZIPを作る %d か所とも共通を入れています" % yobi)
    # 置き場所.txt は掲示板ごとに中身が違うので共通(pushKyotsu)に入れられない。
    # 入れ忘れると、絵のフォルダを見にいく先が無いまま動画を作ることになる。
    # ■ ここが落ちたら、**この board.src.html が古い**（2026-10-08・誤診の記録）
    #
    # 一度これを「作りかけの機能だから止めない」に変えたが、**誤りだった。**
    # 公開中の掲示板を読んだら v144 で、置き場所.txt はZIPの2か所に
    # ちゃんと入っていた。＝ 機能は完成していて、
    # **こちらの scratchpad の board.src.html が遅れているだけ**だった。
    #
    # board.src.html は git に入れていないので、別のセッションが直しても
    # こちらには来ない。**この検査が落ちたら、こちらの掲示板を出してはいけない。**
    # 出すと相手の作業（掲示板2枚・置き場所）を丸ごと消す。
    #
    # そのときの渡し方は「公開中の掲示板を読んで、中の py-slideshow だけ
    # 差し替えて出す」。board_v145.html を作ったのがその手順。
    nb = len(re.findall(r'name:"置き場所\.txt"', src))
    if nb < 2:
        warui.append(u"置き場所.txt がZIPに %d か所しかありません"
                     u"（この board.src.html が古い可能性。公開中のものを確かめること）" % nb)
        print(u"× 置き場所.txt がZIPの %d か所にしか入っていません" % nb)
        print(u"   この board.src.html が古いかもしれません。")
        print(u"   公開中の掲示板を読んでから、まるごと出さずに中身だけ差し替えてください。")
    else:
        print(u"○ 置き場所.txt も ZIPの %d か所とも入ります" % nb)
    nai = [k for k in KYOTSU if u'"%s"' % k not in src]
    if nai:
        warui.append(u"共通に入っていない: " + u" ".join(nai))
        print(u"× 共通の一覧に無い: " + u" ".join(nai))
    else:
        print(u"○ 共通 %d件が pushKyotsu で全パックに入ります" % len(KYOTSU))

# 演出.txt が名前を出している音は、全部パックに入っていること。
# ドーン.mp3 を足したとき、掲示板に入れ忘れて「音が鳴らない」になりかけた。
# ZIP も Prepare も script[data-se] をまとめて配るので、ここが1か所で足りる。
oto = set()
for line in io.open(os.path.join(V, u"演出.txt"), encoding="utf-8-sig") \
        .read().replace("\r\n", "\n").split("\n"):
    if line.lstrip().startswith(u"#") or not line.strip():
        continue
    c = [x.strip() for x in line.split(u"\t") if x.strip()]
    if len(c) >= 3 and c[0] == u"区切り":
        oto.add(c[2])
    elif len(c) >= 2 and c[0] == u"章タイトルの音":
        oto.add(c[1])
# ■ 「素材が無い」と「配り忘れ」を取りちがえない（2026-10-18）
#
# 音は掲示板に base64 で入っている。board.src.html は <!--DOCS--> の
# 差し込み前の型なので、**型を見ているときは音が入っていなくて当たり前。**
# 作業場所に 効果音/ が無いときも同じ。
# そこを「×配り忘れ」と出すと、本当の配り忘れが埋もれる。
kata = u"data-se=" not in src
oto_nai = not os.path.isdir(os.path.join(V, u"効果音"))
if kata or oto_nai:
    riyuu = u" / ".join(
        ([u"掲示板が型（音は差し込み前）"] if kata else [])
        + ([u"作業場所に 効果音/ が無い"] if oto_nai else []))
    SHUKUDAI.append(u"効果音の配りは見ていません（%s）" % riyuu)
    print(u"… 効果音の配りは見ていません（%s）" % riyuu)
    nuke = []
else:
    nuke = sorted(x for x in oto
                  if u'data-se="%s"' % x not in src
                  or not os.path.exists(os.path.join(V, u"効果音", x)))
if nuke:
    warui.append(u"効果音が配られていません: " + u" ".join(nuke))
    print(u"× 演出.txt が使う音が掲示板に入っていません: " + u" ".join(nuke))
else:
    print(u"○ 演出.txt が使う音 %d件とも、掲示板から全パックに入ります（%s）"
          % (len(oto), u" ".join(sorted(oto))))

# 動画一覧.txt の1本ごとに、掲示板の SCRIPTS に件があるか。
# build.py も最後に見るが、そこまで20項目ぜんぶ走ってからになるので、ここでも見る。
# まだ台本が無い動画は、掲示板にも載せようがない。できてから見る。
nai_sc = [v.shirushi for v in _DOUGA
          if v.namae not in MIKANSEI
          and not re.search(r"^    %s:\{name:" % re.escape(v.shirushi), src, re.M)]
if nai_sc:
    warui.append(u"board.src.html の SCRIPTS に無い動画: " + u" ".join(nai_sc))
    print(u"× SCRIPTS に無い動画: " + u" ".join(nai_sc))
else:
    print(u"○ 動画 %d本とも SCRIPTS に件があります" % (len(_DOUGA) - len(MIKANSEI)))

# 節の data-board が、build.py の知っている掲示板だけを指しているか
ban_src = set(re.findall(r'<section data-board="([^"]+)"', src))
ban_ichiran = set(v.ban for v in _DOUGA)
shiranai = ban_src - ban_ichiran
if shiranai:
    warui.append(u"data-board に動画が1本も無い掲示板: " + u" ".join(sorted(shiranai)))
    print(u"× data-board に動画が1本も無い掲示板: " + u" ".join(sorted(shiranai)))
else:
    print(u"○ 掲示板 %s … 節の印と動画一覧.txt が合っています"
          % u" / ".join(sorted(ban_ichiran)))

for d in DOUGA:
    for tag, nm in ((u"over", u"画面表示"), (u"plan", u"画像プラン")):
        f = os.path.join(V, u"%s_%s.txt" % (nm, NAMAE[d]))
        if not os.path.exists(f):
            warui.append(u"%s がありません" % os.path.basename(f))
            print(u"× %s がありません" % os.path.basename(f))

# ── ⑥ 本体が最後まで走るか ──────────────────────────
midashi(u"⑥", u"本体を小さな材料で本当に走らせる")
r = subprocess.run([sys.executable, os.path.join(V, u"煙テスト.py")],
                   cwd=V, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                   env=dict(os.environ, PYTHONIOENCODING="utf-8"))
print(r.stdout.decode("utf-8", "replace").rstrip())
if r.returncode != 0:
    warui.append(u"make_slideshow.py が最後まで走りません")

# ── ⑦ 名前のぶつかり ────────────────────────────────
midashi(u"⑦", u"同じ名前を2回定義していないか")
ms = io.open(os.path.join(V, "make_slideshow.py"), encoding="utf-8").read()
mita = {}
for m in re.finditer(r"^([A-Z][A-Z0-9_]*)\s*=", ms, re.M):
    mita.setdefault(m.group(1), []).append(ms[:m.start()].count("\n") + 1)
butsu = {k: v for k, v in mita.items() if len(v) > 1}
if butsu:
    for k, v in sorted(butsu.items()):
        warui.append(u"%s が %s 行目で2回定義されています" % (k, u"と".join(map(str, v))))
        print(u"× %-14s %s 行目" % (k, u" / ".join(map(str, v))))
    print(u"  （あとの定義が前を上書きします。--mitame が dict になった原因がこれ）")
else:
    print(u"○ 大文字の定数に、同じ名前の2回定義はありません")

# ── ⑧ パック版 ──────────────────────────────────────
midashi(u"⑧", u"パック版が掲示板の版と合っているか")
src2 = io.open(keijiban()[0], encoding="utf-8").read() \
    if keijiban()[0] else u""
m = re.search(r'PACK_VERSION\s*=\s*"v(\d+)"', src2)
# ■ 出した版の控えは**リポジトリに置く**（2026-10-18）
#
# ここは作業場所の親に置いていた。/tmp が消えると 0 に戻るので、
# ⑧ は「前回出したのは v0」としか言えず、
# **版を上げ忘れても必ず通ってしまう。**見張りとして働いていなかった。
# （実際、コンテナが作り直されたあと v159 を v0 と比べていた）
oboe = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                    ".claude", "video", u".出した版.txt")
if not os.path.exists(oboe) and os.path.exists(os.path.join(HERE, u".出した版.txt")):
    oboe = os.path.join(HERE, u".出した版.txt")
dashita = 0
if os.path.exists(oboe):
    try:
        dashita = int(io.open(oboe, encoding="utf-8").read().strip() or 0)
    except ValueError:
        dashita = 0
if not m:
    warui.append(u"PACK_VERSION が見つかりません")
    print(u"× PACK_VERSION が見つかりません")
elif int(m.group(1)) <= dashita:
    warui.append(u"パック版 v%s が前回出した v%d 以下です（上げ忘れ）"
                 % (m.group(1), dashita))
    print(u"× パック版 v%s は前回 v%d 以下。上げてください" % (m.group(1), dashita))
else:
    print(u"○ パック版 v%s（前回出したのは v%d）" % (m.group(1), dashita))
    print(u"   出したら .出した版.txt に %s を書くこと" % m.group(1))

# ── ⑩ 字幕が言葉の途中で折り返していないか ──────────
midashi(u"⑩", u"字幕が言葉の途中で折り返していないか")
r = subprocess.run([sys.executable, os.path.join(V, u"折り返し検査.py")],
                   cwd=V, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                   env=dict(os.environ, PYTHONIOENCODING="utf-8"))
print(r.stdout.decode("utf-8", "replace").rstrip())
if r.returncode != 0:
    warui.append(u"字幕が言葉の途中で折り返しています")

# ── ⑨ 演出が本人のクセに合っているか ────────────────
midashi(u"⑨", u"演出が本人の編集のクセに合っているか")
r = subprocess.run([sys.executable, os.path.join(V, u"演出あわせ.py")],
                   cwd=V, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                   env=dict(os.environ, PYTHONIOENCODING="utf-8"))
print(r.stdout.decode("utf-8", "replace").rstrip())
if r.returncode != 0:
    warui.append(u"演出が本人の編集のクセから離れています")

# ── ⑪ menu.ps1 の構造 ───────────────────────────────
midashi(u"⑪", u"menu.ps1 が壊れていないか")
node = shutil.which("node")
if not node:
    print(u"… node が無いので、この検査はとばします")
else:
    out_ps1 = os.path.join(HERE, "_menu.ps1")
    r = subprocess.run([node, os.path.join(V, "menu_dump.js"),
                        keijiban()[0] or u"", out_ps1],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if r.returncode != 0:
        print(r.stdout.decode("utf-8", "replace")[-800:])
        warui.append(u"menu.ps1 を取り出せませんでした")
    else:
        r = subprocess.run([sys.executable, os.path.join(V, u"ps1検査.py"), out_ps1],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           env=dict(os.environ, PYTHONIOENCODING="utf-8"))
        print(r.stdout.decode("utf-8", "replace").rstrip())
        if r.returncode != 0:
            warui.append(u"menu.ps1 の構造に問題があります")
    # ついでに、本物の PowerShell があれば構文そのものを見る。
    # 構造の検査だけでは「書き方が壊れている」を見つけられない。
    pwsh = shutil.which("pwsh") or u"/tmp/claude-0/pwsh/pwsh"
    if os.path.exists(pwsh) and os.path.exists(out_ps1):
        cmd = ('$t=$null;$e=$null;'
               '[void][System.Management.Automation.Language.Parser]::ParseFile('
               '"%s",[ref]$t,[ref]$e);'
               'if($e.Count){foreach($x in $e){Write-Output('
               '"  "+$x.Extent.StartLineNumber+"行目: "+$x.Message)};exit 1}'
               'Write-Output ("○ PowerShell の構文エラーなし（トークン "+$t.Count+"個）")'
               ) % out_ps1.replace("\\", "/")
        r2 = subprocess.run([pwsh, "-NoProfile", "-Command", cmd],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        print(r2.stdout.decode("utf-8", "replace").rstrip())
        if r2.returncode != 0:
            warui.append(u"menu.ps1 に PowerShell の構文エラーがあります")
    else:
        print(u"… pwsh が無いので、構文そのものの検査はとばします")
    if os.path.exists(out_ps1):
        os.remove(out_ps1)

# ── ⑱ 道具が4か所ぜんぶに入っているか ────────────
midashi(u"⑱", u"道具が4か所ぜんぶに入っているか")
# 置き場所・同期・ZIP・Prepare の4つ。片方だけだと黙って消える（3回やった）。
r = subprocess.run([sys.executable, os.path.join(V, u"パック検査.py")],
                   cwd=V, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                   env=dict(os.environ, PYTHONIOENCODING="utf-8"))
print(r.stdout.decode("utf-8", "replace").rstrip())
if r.returncode != 0:
    warui.append(u"道具がパックの4か所ぜんぶに入っていません")

# ── ⑫ 台本に BOM が付いていないか ───────────────────
midashi(u"⑫", u"台本の先頭に見えない文字(BOM)が付いていないか")
# 付いていると、VOICEPEAK に渡す本人のスクリプトが
# cp932 で書けずに落ちる（実際に落ちた）。
# ■ 見る所が足りていなかった（2026-10-07）
#
# ここは「JSの式に \ufeff と書いていないか」だけを見ていた。
# **台本そのものの先頭に BOM が付いていること**は見ていないので、
# 掲示板に残っていた v141 では doc-*-tts 8本ぜんぶに付いていた。
# 本物の台本ファイルを直に見る。build.py も流し込むときに落とす。
warui_bom = []
for m in re.finditer(r'\{name:"(台本_[^"]+\.txt)",\s*text:\s*([^,}]+)\}', src):
    if u"ufeff" in m.group(2):
        warui_bom.append(m.group(1))
for (nm, sub, tts) in DAIHON:
    for michi in (sub, tts):
        f = os.path.join(B, michi)
        if os.path.exists(f) and io.open(f, "rb").read(3) == b"\xef\xbb\xbf":
            warui_bom.append(os.path.basename(f))
if warui_bom:
    for f in sorted(set(warui_bom)):
        warui.append(u"%s に BOM が付いています" % f)
        print(u"× %s に BOM が付いています" % f)
else:
    print(u"○ 台本に BOM は付いていません")
if u"$env:PYTHONIOENCODING = 'utf-8'" not in src:
    warui.append(u"menu.ps1 が PYTHONIOENCODING を立てていません")
    print(u"× menu.ps1 が PYTHONIOENCODING を立てていません")
else:
    print(u"○ 画面の文字コードを UTF-8 にそろえています")

# ── ⑬ 章タイトルのカード ────────────────────────────
midashi(u"⑬", u"章タイトルのカードが右半分に収まるか")
r = subprocess.run([sys.executable, os.path.join(V, u"カード検査.py")],
                   cwd=V, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                   env=dict(os.environ, PYTHONIOENCODING="utf-8"))
print(r.stdout.decode("utf-8", "replace").rstrip())
if r.returncode != 0:
    warui.append(u"章タイトルのカードが右半分からはみ出します")

# ── ⑭ 決め方を直したら、割り当て表が作り直されるか ────────────
midashi(u"⑭", u"決め方を直したら、割り当て表が作り直されるか")
# 指紋が設定ファイルしか見ていなかったせいで、こちらが決め方を直しても
# 前の割り当て表がそのまま使われ、直したことが空振りした。2回やっている。
#   1回目 絵の借り方を直した回   2回目 字幕と音声のずれを直した v129
# 手で上げる版は忘れるので、いまは決め方の関数のソースそのものを
# 指紋に混ぜている。ここが外れていないかを見る。
ms = io.open(os.path.join(V, "make_slideshow.py"), encoding="utf-8").read()
HISSU = [u"kugiri_awase", u"koma_awase", u"timeline_from_parts_srt",
         u"place_in_chunk", u"assign_images",
         u"refine_cues", u"split_by_kuten", u"split_text_by_time",
         u"koe_to_awaseru", u"jissoku_wariai"]
m_k = re.search(r"def kime_kata_shirushi\(\):(.*?)\ndef ", ms, re.S)
tsukatte = u"kime_kata_shirushi()" in ms.split(u"def inputs_fingerprint")[-1][:1500]
if not m_k:
    warui.append(u"kime_kata_shirushi が make_slideshow.py にありません")
    print(u"× kime_kata_shirushi がありません（決め方を直しても空振りします）")
elif not tsukatte:
    warui.append(u"inputs_fingerprint が kime_kata_shirushi を使っていません")
    print(u"× 指紋に決め方の印が入っていません（直しても空振りします）")
else:
    # ■ ファイル全体を見ているか（2026-10-08・3回目の空振りのあと）
    #
    # 手で並べた関数だけを見ていたせいで、字幕を割る所が抜けていた。
    # 本人の v144 が「⑥ 前回の割り当て表をそのまま使用」になり、
    # 直した処理が1行も動かなかった。並べ忘れは3回起きている。
    zentai = u"getsource(sys.modules[__name__])" in m_k.group(1)
    nai = [k for k in HISSU if k not in m_k.group(1)]
    if not zentai:
        warui.append(u"決め方の印が make_slideshow.py 全体を見ていません")
        print(u"× 印が関数の選び方に頼っています。並べ忘れると空振りします。")
    elif nai:
        warui.append(u"決め方の印に入っていない関数: " + u" ".join(nai))
        print(u"× 次の関数が印に入っていません。直しても空振りします:")
        for k in nai:
            print(u"   " + k)
    else:
        print(u"○ make_slideshow.py を1文字でも直せば、割り当て表は必ず作り直されます"
              u"（関数を並べ忘れようがありません）")

# ── ⑮ 人物ルールの条件が、本当にあるタグか ──────────
midashi(u"⑮", u"人物ルールの条件が、出てくるタグかどうか")
r = subprocess.run([sys.executable, os.path.join(V, u"人物ルール検査.py")],
                   cwd=V, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                   env=dict(os.environ, PYTHONIOENCODING="utf-8"))
print(r.stdout.decode("utf-8", "replace").rstrip())
if r.returncode != 0:
    warui.append(u"人物ルールに、絶対に当たらない条件があります")

# ── ⑯ 字幕と声がずれていないか（作った材料で実測）────────────
midashi(u"⑯", u"字幕と声がずれていないか（実測）")
# 「まだずれています」を何度も往復した。こちらで測れないものは、こちらで直せない。
# 本物と同じ形の材料を作って、出来た割り当てと正解を突き合わせて測る。
# 1〜2分かかるが、ここを省くと同じ往復が必ずまた起きる。
r = subprocess.run([sys.executable, os.path.join(V, u"ずれ検査.py"), u"--回", u"2"],
                   cwd=V, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                   env=dict(os.environ, PYTHONIOENCODING="utf-8"))
print(r.stdout.decode("utf-8", "replace").rstrip())
if r.returncode != 0:
    warui.append(u"字幕と声がずれています（ずれ検査.py）")

# ── ㉑ ずれ実測.py が最後まで走るか ──────────────────
midashi(u"㉑", u"ずれ実測.py が、ずれのある材料でも最後まで走るか")
# ■ **本人のパソコンで2版続けて落ちた。**（2026-10-18）
#
# ずれ実測.py は本人に配る道具で、動画のあとに必ず走る。
# ところが検査はこの道具を**1度も走らせていなかった。**
#
#   v160  mato を4つ組にしたのに、1か所を3つで受けたまま出した
#   v161  それを直したが、**同じ形の別の行**を見落とした（zure は7つ組）
#
# どちらも1行で直る壊れ方で、**1回走らせれば捕まった。**
# しかも落ちたのは2回とも「ずれがあったときだけ通る行」だったので、
# 材料にはわざと 0.45秒超のずれと、声の途中の切り替わりを混ぜてある。
# **通らない枝は、壊れても分からない。**
r = subprocess.run([sys.executable, os.path.join(V, u"_実測テスト.py")],
                   cwd=V, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                   env=dict(os.environ, PYTHONIOENCODING="utf-8"))
print(r.stdout.decode("utf-8", "replace").rstrip())
if r.returncode != 0:
    warui.append(u"ずれ実測.py が本人のパソコンで落ちます")

# ── ㉒ 切れ目が「間の右端」に乗るか ────────────────
midashi(u"㉒", u"切れ目が「間の右端」に乗るか（音ズレの元）")
# ■ 本人に6回「音ズレ駄目」と言われた原因（2026-10-21）
#
# 切れ目は正しい「間」に入っていた。**その間の真ん中に置いていた。**
# 本人の道具はこう測る。
#     moto = 字幕の開始 + 0.12秒（声が出るはずの時刻）
#     c    = 次の声が実際に出た時刻（無音の終わり）
# だから「間の終わり − 0.12秒」に無いとずれ 0 にならない。
# 真ん中に置くと右端までの距離がそのままずれになり、
# **必ず「先に進む」側に出る**（本人の53枚中52枚がそれ）。
#
# ここが元に戻っていないかを毎回見る。
# 古い版に当てて、ちゃんと5件落ちることを確かめてから入れた。
r = subprocess.run([sys.executable, os.path.join(V, u"_右端テスト.py")],
                   cwd=V, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                   env=dict(os.environ, PYTHONIOENCODING="utf-8"))
print(r.stdout.decode("utf-8", "replace").rstrip())
if r.returncode != 0:
    warui.append(u"切れ目が「間の右端」に乗りません（音ズレが戻ります）")

# ── ㉓ 差し替え.txt を、書きまちがいも含めて読めるか ──────────
midashi(u"㉓", u"差し替え.txt を、書きまちがいも含めて読めるか")
# ■ v166 で本人の動画が1本も作れなくなった（2026-10-22）
#
#   AttributeError: 'tuple' object has no attribute 'split'
#
# 「番号がまちがっているとき、使える幅まで出す」を足したときの誤り。
# code_norm は文字列ではなく (期,話,通し番号) の組を返す。
# **落ちたのは「番号がまちがっているとき」だけ通る枝**で、
# こちらの材料には絵の番号が無いので、検査は一度もそこを通らなかった。
# 70節（ずれ実測.py を2版続けて落とした）とまったく同じ失敗。
# 番号のある絵をその場で作って、合っている番号・無い番号・
# でたらめな文字・紙の候補を全部通す。
r = subprocess.run([sys.executable, os.path.join(V, u"_差し替えテスト.py")],
                   cwd=V, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                   env=dict(os.environ, PYTHONIOENCODING="utf-8"))
print(r.stdout.decode("utf-8", "replace").rstrip())
if r.returncode != 0:
    warui.append(u"差し替え.txt の読み取りが本人のパソコンで落ちます")

# ── ㉔ セリフの人が、全員その絵に写っているか ──────────────
midashi(u"㉔", u"セリフに出てくる人が、全員その絵に写っているか")
# ■ 本人の指定（何度も言われている・**マスト**）
#
#   > せめて音声や字幕で出てくる登場人物と画像に載っている人物くらい
#   > 合わせてください。これはマストです。
#
# 前の版は割り当ても採点も「**名前のうち誰か1人**でも写っていれば合格」で、
#   「ルーデウスはロキシーと結婚しているんですね。」
#     → ルーデウスと男2人の絵（ロキシーが居ない）
# が無言で通り、採点は「ちゃんと合っていそう 193か所」と出していた。
# **同じ見落としを、割り当てと採点の両方でやっていた。**
#
# 2人の名前が出ている文で、2人とも写っている絵があるならそれを選ぶこと。
# 無ければ無理に変えないこと。採点が足りない人を名指しすること。
r = subprocess.run([sys.executable, os.path.join(V, u"_人そろえテスト.py")],
                   cwd=V, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                   env=dict(os.environ, PYTHONIOENCODING="utf-8"))
print(r.stdout.decode("utf-8", "replace").rstrip()[-1800:])
if r.returncode != 0:
    warui.append(u"セリフの人が、絵に全員写っていません（本人のマスト）")

# ── ⑰ 絵を数字ひとつで直す仕組みが働くか ────────────
midashi(u"⑰", u"絵を数字ひとつで直す仕組みが働くか")
# 本人の工数をいちばん食うのが絵の直し。
# 候補の出し方・紙の数字・本人の指定の優先、どれが欠けても手間が戻る。
r = subprocess.run([sys.executable, os.path.join(V, u"直す検査.py")],
                   cwd=V, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                   env=dict(os.environ, PYTHONIOENCODING="utf-8"))
print(r.stdout.decode("utf-8", "replace").rstrip())
if r.returncode != 0:
    warui.append(u"絵を直す仕組みが働いていません（直す検査.py）")

# ── ⑲ 絵と字幕が同じコマで切り替わるか ────────────
midashi(u"⑲", u"絵と字幕が同じコマで切り替わるか")
# 本人の指摘「字幕と音声はあっているが、字幕と画像の切り替わりがずれている」。
# 推測で直さず、**出来た動画のコマを数えて**確かめる。章カードの有無の両方。
r = subprocess.run([sys.executable, os.path.join(V, u"絵と字幕の検査.py")],
                   cwd=V, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                   env=dict(os.environ, PYTHONIOENCODING="utf-8"))
print(r.stdout.decode("utf-8", "replace").rstrip())
if r.returncode != 0:
    warui.append(u"絵と字幕が同じコマで切り替わっていません")

# ── ⑳ 本人の直しを、機械だけで再現できるか ────────────
midashi(u"⑳", u"本人の直しを、機械だけで再現できるか")
# 本人が 29〜37番の絵を直し、**理由を全部書いてくれた**（2026-10-06）。
# 理由はぜんぶ「その1行だけでは分からないこと」だった。
#   「この子供」→ 前の文の「ルーデウスとロキシーのその子供が、」
#   「それが、」 → 前の文の「オルステッドと手を組み…」
# 台本の前後から読む仕組みを入れたので、**本人の答えと同じになるか**を毎回見る。
# ここが落ちたら、本人の工数がまた増えるということ。
r = subprocess.run([sys.executable, os.path.join(V, u"文脈検査.py")],
                   cwd=V, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                   env=dict(os.environ, PYTHONIOENCODING="utf-8"))
print(r.stdout.decode("utf-8", "replace").rstrip())
if r.returncode != 0:
    warui.append(u"本人の直し(29〜37番)を機械だけで再現できていません（文脈検査.py）")

# ── ㉕ 台本を2周 添削する（事実との乖離・言い方）───────────────
midashi(u"㉕", u"台本を2周 添削する（事実との乖離・言い方）")
# ■ 本人の指定（2026-11-08）
#
#   「今後はあなたの方でも2回は事実との乖離や間違いがないのか毎回添削する」
#
# 本人が11本を読んで、こちらが落としていたものを11件出してくれた。
# そのうち**機械で止められるもの**をここに入れた。1周目と2周目は別の物を見る：
#
#   1周目（放送情報検査.py）… 第一期の 年・季・話数・制作・原作・掲載誌・なろう
#   2周目（事実検査.py）  … 続編の数・劇場版の有無・「放送」と「公開」・
#                            並び順・つなぎの年・最上級の限定・軸ごとの「いちばん」
#   3周目（作品メモ検査.py）… **調べて確かめた中身**（人物の立場・筋）との突き合わせ。
#                            本人の指定（2026-11-09）で `作品メモ.txt` を控えにした。
#                            「言わない」欄に**実際に間違えた言い方**を入れてあるので、
#                            同じ間違いは二度と黙って戻らない。
#   そのうえで（添削検査.py）… 本人の添削4つ・立場・100字・段落・言いまちがい
#
# **「放送情報.txt にある＝確かめた」ではない。** 確かめていたのは第一期だけで、
# 「第二期まで放送されています」は誰も見ていなかった（100カノは第三期まで出ていた）。
#
# ここで止められないもの（人が読む所）:
#   人物の立場・あらすじの中身。本人が見つけたのは全部これだった ──
#   五条新菜は衣装ではなく**頭師**／古見さんは只野と**だけ**ではない／
#   ダンダダンは信じているものが**逆**／ルルーシュは**亡国ではなく帝国の**皇子。
#   だから㉕を通しても「読んだ」ことにはならない。
DAIHON_ICHIRAN = []
try:
    for _ln in io.open(os.path.join(V, u"動画一覧.txt"), encoding="utf-8-sig"):
        _t = _ln.rstrip(u"\n").replace(u"\r", u"")
        if not _t or _t.startswith(u"#"):
            continue
        _c = _t.split(u"\t")
        if len(_c) >= 3:
            _michi = os.path.join(B, _c[2].replace(u"/", os.sep))
            if os.path.isfile(_michi):
                DAIHON_ICHIRAN.append(_michi)
except Exception as e:
    print(u"（動画一覧.txt が読めません: %s）" % e)

if not DAIHON_ICHIRAN:
    print(u"（台本が1本も無いので、添削は飛ばします）")
else:
    for _na, _dougu in ((u"1周目 年・季・話数・制作・原作", u"放送情報検査.py"),
                        (u"2周目 続編・劇場版・言い方", u"事実検査.py"),
                        (u"3周目 人物の立場・筋（控え）", u"作品メモ検査.py"),
                        (u"本人の添削4つ・立場・100字", u"添削検査.py")):
        _p = os.path.join(V, _dougu)
        if not os.path.isfile(_p):
            print(u"（%s が無いので飛ばします）" % _dougu)
            continue
        _r = subprocess.run([sys.executable, u"-I", _p] + DAIHON_ICHIRAN,
                            cwd=V, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            env=dict(os.environ, PYTHONIOENCODING="utf-8"))
        _out = _r.stdout.decode("utf-8", "replace").rstrip()
        _warn = [x for x in _out.split(u"\n") if x.lstrip().startswith((u"×", u"!"))]
        print(u"  %-26s %s" % (_na, u"○ 通りました" if _r.returncode == 0
                               else u"× 落ちました"))
        for x in _warn[:12]:
            print(u"     " + x.strip())
        if _r.returncode != 0:
            warui.append(u"台本の添削が通りません（%s）" % _dougu)

# ── ㉖ 作品の頭の1文が公式画像になるか ─────────────────
midashi(u"㉖", u"作品の頭の1文が公式画像になるか（20選）")
# ■ 本人の指定（2026-11-10）
#
#   > ここでは二枚目の画像のような字幕配置で、画像のオフィシャルのもの。
#   > C:\Youtube動画\おすすめアニメ\画像 … アニメ作品ごとに保存しており、
#   > 公式画像は「1」という名前で保存しております。
#
# **公式画像は本人のパソコンにしかありません。** こちらの作業場所には
# 作品フォルダも 1.jpg も無いので、**この枝はこちらでは一度も通りません。**
# 「通らない枝は、壊れても分からない」── ㉑・㉓ とまったく同じ形なので、
# 作品フォルダをその場で作って、引ける・引けない・外のものを拾わない・
# 章カードも同じ絵にする・はじめにには付けない を全部通します。
r = subprocess.run([sys.executable, os.path.join(V, u"_公式テスト.py")],
                   cwd=V, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                   env=dict(os.environ, PYTHONIOENCODING="utf-8"))
print(r.stdout.decode("utf-8", "replace").rstrip())
if r.returncode != 0:
    warui.append(u"作品の頭の1文が公式画像になりません（本人の指定）")

# ── ㉗ おすすめ紹介の回で、別の作品の絵が出ないか ─────────────
midashi(u"㉗", u"おすすめ紹介の回で、別の作品の絵が出ないか")
# ■ 本人のログ（2026-11-11・ラブコメ20選 v191）
#
#     使った話数: ゆびさきと恋々 41枚 / 乙女ゲー世界 39枚 / エヴァ 20枚 …
#     採点  ひどい (人・話数ちがい) : 207 か所
#
# ラブコメ20選の動画に、紹介していない作品の絵が出ていた。重なっていたのは3つ。
#   ① 4列目の名前が本人のフォルダと1文字ちがう（ヤバイ／ヤバい・育てかた／育て方）。
#      11本を突き合わせたら **36個** あった
#   ② おすすめ紹介の絵には1枚ごとの説明がまだ無い（12961枚ぜんぶ）。
#      札が当たらないので、話数マップの言葉が合う**別の作品**へ出ていった
#   ③ 作品のフォルダが無い章は、前の章の作品とカタログ全体から借りていた
#
# **3つとも、こちらの材料では一度も通らない枝だった**（本人のフォルダ名を
# 持っていなかった／材料の絵には説明が付いている）。
# 本人のフォルダ 320個を 本人のフォルダ.txt に写し、毎回くらべる。
for _dougu, _nani in ((u"フォルダ検査.py", u"4列目の名前が本人のフォルダに当たりません"),
                      (u"_作品フォルダテスト.py", u"おすすめ紹介の回で別の作品の絵が出ます")):
    r = subprocess.run([sys.executable, os.path.join(V, _dougu)],
                       cwd=V, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    print(r.stdout.decode("utf-8", "replace").rstrip()[-2600:])
    if r.returncode != 0:
        warui.append(_nani)

# ── ㉘ おすすめ紹介の回を、小さな材料で本当に最後まで作る ─────────
midashi(u"㉘", u"おすすめ紹介の回を、小さな材料で本当に作る（題字・©・はじめに）")
# ■ 本人の指定（2026-11-15・ラブコメ20選を見て）
#   ① はじめにの絵は紹介する作品の中から・右上の「はじめに」は出さない
#   ② 左上は、いま出ている絵の作品の ©表記
#   ③ 作品が切り替わるシーンはエフェクトで切り替える
#   ④ タイトルと制作会社を言うところは、公式画像＋下の帯に「制作：○○」「作品名」
#
# 4つとも「作品フォルダの回」だけの枝で、⑥ の煙テスト（無職転生の形）は一度も通らない。
# 作品フォルダ・公式画像・著作権.txt をその場で作り、完成.mp4 まで走らせて、
# 字幕ファイルの中身（帯・左上・右上）と一覧（別の作品の絵が無いこと）を見る。
r = subprocess.run([sys.executable, os.path.join(V, u"_題字テスト.py")],
                   cwd=V, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                   env=dict(os.environ, PYTHONIOENCODING="utf-8"))
print(r.stdout.decode("utf-8", "replace").rstrip()[-2600:])
if r.returncode != 0:
    warui.append(u"おすすめ紹介の回が最後まで作れません（題字の画面・©・はじめに）")

# ── ㉙ 入れ替え表で選んだ絵が、本当に動画に出るか ─────────────────
midashi(u"㉙", u"入れ替え表で選んだ絵が、本当に動画に出るか")
# ■ 本人の指定（2026-11-15）「入れ替え表作って」
#
#   確認用/入れ替え表.html → 押して選んで保存（irekae.txt）→ はじめる.bat → 2
#
# 表を作る所・取り込む所・差し替え.txt を読む所・題字の画面が1つでも食いちがうと、
# **本人が押した絵が黙って当たらない。** 小さな材料で3回作って、
# 2回目に選んだ絵が一覧に出ること・3回目に二重に取り込まないことまで見る。
r = subprocess.run([sys.executable, os.path.join(V, u"_入れ替えテスト.py")],
                   cwd=V, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                   env=dict(os.environ, PYTHONIOENCODING="utf-8"))
print(r.stdout.decode("utf-8", "replace").rstrip()[-2600:])
if r.returncode != 0:
    warui.append(u"入れ替え表で選んだ絵が、動画に出ません")

# ── ㉚ おすすめ紹介の回は、無職転生のための段を通らないか ─────────────
midashi(u"㉚", u"おすすめ紹介の回は、無職転生のための段を通らないか")
# ■ 本人の指定（2026-11-17）「毎回無職転生を見る必要はないです。…最低限のことだけを」
#
#   画像カタログ・話数マップ・挨拶のロキシー・当て方.txt の言葉・採点・直す.py は
#   無職転生の絵の説明を見る段で、おすすめ紹介の絵には1枚も当たらない。
#   あわせて、作っている間に消えた絵で「画像が見つかりません」と止まらないことも見る。
r = subprocess.run([sys.executable, os.path.join(V, u"_おすすめ最低限テスト.py")],
                   cwd=V, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                   env=dict(os.environ, PYTHONIOENCODING="utf-8"))
print(r.stdout.decode("utf-8", "replace").rstrip()[-2600:])
if r.returncode != 0:
    warui.append(u"おすすめ紹介の回が、無職転生のための段を通っています（または消えた絵で止まります）")

# ── ㉛ おすすめ紹介の回は、作品ごとに別の曲が流れるか ─────────────
midashi(u"㉛", u"おすすめ紹介の回は、作品ごとに別の曲が流れるか")
# ■ 本人の指定（2026-11-17）「使用するBGMは C:\Youtube動画\おすすめアニメ\BGM から使用し、
#   作品ごとに音楽は別のものを使うようにしてください」
#   周波数の違うためしの曲で動画を作り、出来た bgm.wav を区切りごとに聞き分ける。
r = subprocess.run([sys.executable, os.path.join(V, u"_BGMテスト.py")],
                   cwd=V, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                   env=dict(os.environ, PYTHONIOENCODING="utf-8"))
print(r.stdout.decode("utf-8", "replace").rstrip()[-2600:])
if r.returncode != 0:
    warui.append(u"おすすめ紹介の回で、作品ごとに別の曲が流れていません")

# ── ㉜ オープニングと、長く映る絵の動き ─────────────
midashi(u"㉜", u"オープニングの「1」が頭に付くか・長く映る絵が最後まで動くか")
# ■ 本人の指定（2026-11-18）「04_オープニング に入った「1」という動画を、すべての動画の最初に」
#   「しっかり最初から最後まで動かすように…動きが途中で終わってしまうものは拡大具合を調整」
#   オープニングは本人のパソコンにしか無く、こちらで一度も通らない枝。動きもコマを比べないと
#   分からない。本人の新しい並び（01_画像・02_BGM・04_オープニング）で完成.mp4 まで作って見る。
r = subprocess.run([sys.executable, os.path.join(V, u"_オープニングテスト.py")],
                   cwd=V, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                   env=dict(os.environ, PYTHONIOENCODING="utf-8"))
print(r.stdout.decode("utf-8", "replace").rstrip()[-2600:])
if r.returncode != 0:
    warui.append(u"オープニングが付かないか、長く映る絵が途中で止まっています")

# ── ㉝ スマホで見る・絵を選ぶ ─────────────
midashi(u"㉝", u"スマホで動画と作品の絵を見て、絵を選べるか（ボードの本物の JS で）")
# ■ 本人の指定（2026-11-19）「スマホからでも画像の変更依頼ができるように、制作ボード側から、
#   説明に登場する作品の画像一覧と、生成した動画が見えるようにしたい」
#   確認用/スマホ用 を作る → パソコンで上げる → スマホで見て選ぶ → irekae.txt → メニューが取り込む、を
#   偽の置き場と控えで通す（ブラウザは node の Playwright）。
r = subprocess.run([sys.executable, os.path.join(V, u"_スマホテスト.py")],
                   cwd=V, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                   env=dict(os.environ, PYTHONIOENCODING="utf-8"))
print(r.stdout.decode("utf-8", "replace").rstrip()[-2600:])
if r.returncode != 0:
    warui.append(u"スマホで見る・絵を選ぶ が、どこかでつながっていません")

# ── ㉞ 作業フォルダの新しい並び ─────────────
midashi(u"㉞", u"作業フォルダの新しい並び（01_台本・02_音声・03_動画・04_確認用・99_確認不要）")
# 本人の指定（2026-11-20）。前の並びの作業フォルダを 並び替え.py が引っ越し（何も消さない・2回目は何もしない）、
# 99_確認不要 から道具を動かすと 02/03/04 に書く（動画まで本当に作る）。メニューとパック（bat・zip の並び）は
# ボードの本物の文字から取り出して、名前と道が道具とそろっているかを見る（PowerShell はこちらで動かせない）。
r = subprocess.run([sys.executable, os.path.join(V, u"_並びテスト.py")],
                   cwd=V, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                   env=dict(os.environ, PYTHONIOENCODING="utf-8"))
print(r.stdout.decode("utf-8", "replace").rstrip()[-2600:])
if r.returncode != 0:
    warui.append(u"作業フォルダの新しい並びが、どこかでそろっていません")

# ── ㊱ 選び直しを学ぶ ─────────────
midashi(u"㊱", u"選び直しを学ぶ（台本から名前を読む・本人の選び直しから覚えて当てる）")
# 本人の指定（2026-11-21）「変更した内容を蓄積して、データとして解析しどんどん…精度を高めて欲しい」。
# 掲示板にためる・パックに入れる・スマホの並びは ㉝ ⑭⑮ と ㉞ ⑧、道具が読むのは ㉚ ⑥ が見る
r = subprocess.run([sys.executable, os.path.join(V, u"_学びテスト.py")],
                   cwd=V, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                   env=dict(os.environ, PYTHONIOENCODING="utf-8"))
print(r.stdout.decode("utf-8", "replace").rstrip()[-2600:])
if r.returncode != 0:
    warui.append(u"選び直しを学ぶ仕組みが、どこかで合っていません")

# ── ㊲ 字幕の色分け ─────────────
midashi(u"㊲", u"字幕の色分け（基本は白・必要な言葉だけ色・フォントと大きさと折り返しは変えない）")
# 本人の指定（2026-12-29）「文字の見やすさ重視の色使いで、基本は今のまま、必要なところだけ色変える感じで、
# フォントや文字の大きさは必ずそのまま固定に」。色の印を消すと「いいえ」と1文字も違わないことを見る
r = subprocess.run([sys.executable, os.path.join(V, u"_色分けテスト.py")],
                   cwd=V, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                   env=dict(os.environ, PYTHONIOENCODING="utf-8"))
print(r.stdout.decode("utf-8", "replace").rstrip()[-2600:])
if r.returncode != 0:
    warui.append(u"字幕の色分けが、どこかで決めごとと合っていません")

# ── まとめ ──────────────────────────────────────────
print(u"\n" + u"=" * 58)
if warui:
    print(u"落ちました。%d件:" % len(warui))
    for x in warui:
        print(u"  ・" + x)
    print(u"\nboard.html は作っていません。直してからもう一度。")
    sys.exit(1)

print(u"全部通りました。")
if "--shirabe" in sys.argv:
    print(u"（--shirabe なので board.html は作っていません）")
    sys.exit(0)

# ■ この2本は HERE(作業場所の親)にしか無いことにしていた（2026-10-18）
#
# /tmp が消えると両方とも消え、「全部通りました」と出した直後に
#     can't open file '.../sync_py.py'
# で EXIT=1 になっていた。**どちらもリポジトリには有る。**
#
# build.py は board.src.html に台本と効果音を流し込んで掲示板を2枚作る。
# この入れ物に台本と効果音は無い（成果物は git に入れない決まり）ので、
# 走らせても**中身の抜けた掲示板**しか出ない。
# 出せない物を作って「出してください」と言うほうが危ないので、
# 材料が無いときは作らずに、その旨を宿題に残す。
#
# なお、いまの渡し方は「公開中の掲示板を読んで、変えたブロックだけ
# 差し替える」なので、board.html を作る道そのものを使っていない
# （メモリ69-3節）。board.src.html は出したあとに合わせる。
_repo_v = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       ".claude", "video")


def _dasu_mono_wo_sorou():
    u"""**出す物を作る道具と型も、リポジトリから写す。**（2026-11-05）

    repo_wo_utsusu() は scratchpad/video/ しか写していなかった。
    ところが build.py と sync_py.py と board.src.html は
    **scratchpad の親**（HERE）のほうを先に見るので、そちらが古いと
    検査は新しい物を見て、出す物は古い物から作られる。

    実際にやった。board.src.html をリポジトリで v185 に上げ、
    ⑧ は「○ パック版 v185」と言ったのに、**出来た掲示板は v184 だった。**
    親のほうの型が v184 のままだったから。

    メモリ93節と、この節の上に並んでいる3つの事故と、同じ形。
    **「出す物と検査する物が違っていた」を4回目にしない。**
    """
    import shutil as _sh
    kaeta = []
    for f in (u"board.src.html", u"build.py", u"sync_py.py"):
        moto = os.path.join(_repo_v, f)
        saki = os.path.join(HERE, f)
        if not os.path.exists(moto):
            continue
        if f == u"board.src.html":
            # 型でないものを写さない（93節：出来上がった掲示板で上書きされた）
            k = io.open(moto, encoding="utf-8", errors="replace").read()
            if u"@@ONLY:" not in k or u"var SCRIPTS" not in k:
                print(u"[注意] リポジトリの board.src.html が型ではないので"
                      u"写しません")
                continue
        if os.path.exists(saki):
            import hashlib as _h

            def h(p):
                return _h.md5(io.open(p, "rb").read()).hexdigest()
            if h(moto) == h(saki):
                continue
        _sh.copy2(moto, saki)
        kaeta.append(f)
    if kaeta:
        print(u"\n出す物の側も、リポジトリから写しました: " + u" / ".join(kaeta))


_dasu_mono_wo_sorou()
for step in ("sync_py.py", "build.py"):
    michi = os.path.join(HERE, step)
    if not os.path.exists(michi):
        michi = os.path.join(_repo_v, step)
    if not os.path.exists(michi):
        SHUKUDAI.append(u"%s が見つからないので動かしていません" % step)
        continue
    if step == "build.py" and not DAIHON:
        SHUKUDAI.append(u"台本がこの入れ物に無いので build.py は動かしていません"
                        u"（中身の抜けた掲示板になるため）")
        print(u"\n── %s ─────────────────────────" % step)
        print(u"… 台本が無いので作りません（落ちたのではなく、作っていません）")
        continue
    print(u"\n── %s ─────────────────────────" % step)
    r = subprocess.run([sys.executable, michi], cwd=os.path.dirname(michi),
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    out = r.stdout.decode("utf-8", "replace").rstrip()
    print(u"\n".join(out.split(u"\n")[-6:]))
    if r.returncode != 0:
        print(out)
        sys.exit(1)
# ── ㉟ スマホの幅で横に動かないか（出来上がった掲示板を見る）──────────
# 本人の画面（2026-11-20・v201）: 指でなぞるとページごと右へ動いた。v201 で足した「作業フォルダの並び」の
# 等幅の枠（pre）が折り返さず 651px まで伸びていた。作った掲示板そのもの（台本・節を流し込んだもの）でしか
# 分からないので、作った直後に iPhone 13・SE の幅で開いて測る。落ちたら出せない名前に替えて止める。
if DAIHON:
    print(u"\n── ㉟ スマホの幅で横に動かないか ─────────────────────────")
    _ban = [os.path.join(HERE, f) for f in (u"board.html", u"board_osusume.html")
            if os.path.exists(os.path.join(HERE, f))]
    r = subprocess.run([sys.executable, os.path.join(_repo_v, u"_はみ出しテスト.py")] + _ban,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    print(r.stdout.decode("utf-8", "replace").rstrip()[-2600:])
    if r.returncode != 0:
        for f in _ban:
            os.replace(f, f + u".はみ出し")
        print(u"\n落ちました。掲示板は出せない名前（.はみ出し）に替えました。直してからもう一度。")
        sys.exit(1)
if SHUKUDAI:
    print(u"")
    print(u"⚠ 作りかけのまま残っていること（出すのは止めません）:")
    for x in SHUKUDAI:
        print(u"   ・" + x)
if DAIHON:
    print(u"\nboard.html ができました。掲示板に出してください。")
else:
    # まるごと出さない。公開中のものを読んで、変えたブロックだけ差し替える。
    print(u"\n次は、公開中の掲示板を読んで**変えたブロックだけ**差し替え、")
    print(u"  python .claude/video/出す前の確認.py <出すもの> --moto <公開中のもの>")
    print(u"を通してから出してください（掲示板をまるごと作り直さないこと）。")
