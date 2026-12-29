# -*- coding: utf-8 -*-
"""
merged.wav + subtitle.srt + 画像フォルダ から スライドショー動画を作ります。

使い方(ふつうはbatから自動で呼ばれます):
    python make_slideshow.py              … 割り当て表を作り、そのまま動画まで作る
    python make_slideshow.py --plan       … 割り当て表(画像割り当て.tsv)だけ作る
    python make_slideshow.py --render     … 既にある割り当て表で動画だけ作り直す

主なオプション:
    --images "C:\\...\\画像フォルダ"   画像の置き場所を変える
    --sec 3.0                          1枚あたりの目安の長さ(秒)
    --fit blur|contain|cover           余白の埋め方(既定 blur = 背景ぼかし)
    --size 1920x1080                   出力サイズ
    --no-sub                           字幕を焼き込まない(既定は焼き込む)
    --font "Meiryo"                    字幕のフォント
    --sub-size 54                      字幕の大きさ(px)
    --sub-chars 20                     字幕1行の文字数(既定は自動)
    --credit "©…"                      左上に出す引用元
    --preview                          字幕の見え方を1枚のPNGで確認する
    --out 完成.mp4                     出力ファイル名

同じフォルダに 画像プラン.txt があると、セリフのキーワードを見て
自動で絵を割り当てます(書式は 画像プラン.txt の冒頭コメント参照)。
画面表示.txt があると、左上に引用元、右上にチャプター名を出します。
"""
import argparse
import hashlib
import io
import math
import os
import re
import shutil
import subprocess
import time
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
try:
    import 置き場所                               # 絵の道は置き場所.txt にだけ書く
    IMGDIR_DEFAULT = 置き場所.gazou()
except ImportError:
    # 検査が作る作業フォルダには、道具を1つだけ持ち込むことがある。
    # そこでは必ず --images が渡るので、この値は使われない。
    IMGDIR_DEFAULT = u""
EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
# ── フォルダの分け方（2026-10-02 本人の指定）──────────────
#   音声/    … merged.wav / subtitle.srt / 音声のもと.txt
#   動画/    … 完成した mp4。1枚ずつは 動画/分割版/
#   確認用/  … チャットに貼る txt（一覧・採点・編集のクセ）
#   その他/  … 作る途中でできるもの（割り当て表・画像一覧・_work など）
# 台本と設定ファイルは、本人が直すものなので、いちばん上に置いたまま。
OTO_DIR = u"音声"
DOUGA_DIR = u"動画"
BUNKATSU_DIR = os.path.join(u"動画", u"分割版")
KAKUNIN_DIR = u"確認用"
SONOTA_DIR = u"その他"
# ■ 作業フォルダの新しい並び（本人の指定・2026-11-20）
#
#   > 自動で生成されるファイルやフォルダがぐちゃぐちゃで見にくいです。…01_画像、02_動画のように、
#   > 分けてください。ここで、動画、音声、はそれぞれ分け、あとの勝手に生成されるフォルダたち
#   > （基本的に私の方で確認不要）なものは、99_確認不要 フォルダを生成し保存してください。
#
#   <作業フォルダ>\01_台本  02_音声  03_動画  04_確認用  99_確認不要（道具・設定・その他・output）
#   道具は 99_確認不要 の中で動く。**道具が「99_」で始まるフォルダにいれば新しい並び**とし、
#   音声・動画・確認用を1つ上の番号付きのフォルダに向ける（その他・output は 99 の中のまま）。
#   台本はメニューが 01_台本 から 99 の中へ写してから道具を動かす（VOICEPEAK など本人の道具が
#   ファイル名だけで呼べるように）。そうでなければ今までの並び（テストの材料もこちら）。
NARABI_SHIN = os.path.basename(HERE).startswith(u"99_")
if NARABI_SHIN:
    OTO_DIR = os.path.join(u"..", u"02_音声")
    DOUGA_DIR = os.path.join(u"..", u"03_動画")
    KAKUNIN_DIR = os.path.join(u"..", u"04_確認用")
    BUNKATSU_DIR = os.path.join(KAKUNIN_DIR, u"分割版")
KAKUNIN_NA = os.path.basename(KAKUNIN_DIR)      # 知らせに出す名前（04_確認用 / 確認用）
# 動画の名前 ＝ 作業フォルダの名前。新しい並びでは道具は 99_確認不要 にいるので、その1つ上。
# 入れ替え表・スマホ用の #@title と、作品ごとの BGM の割り当ての種に使う。
# **HERE の名前をそのまま使うと、どの動画も「99_確認不要」になる**（スマホ用がほかの動画を上書きし、
# irekae.txt の見分けも効かない。v201 を出す前に見つけた）。
DOUGA_NA = os.path.basename(os.path.dirname(os.path.abspath(HERE)) if NARABI_SHIN else os.path.abspath(HERE))


def ass_path(p):
    u"""字幕ファイルの場所を、ffmpeg のフィルタに渡せる形にする。

    Windows の「C:\\…」はフィルタの中では「C\\:\\…」と書かないと、
    「:」が引数の区切りとみなされて落ちる。
    """
    q = os.path.relpath(p, HERE).replace("\\", "/")
    return q.replace(":", "\\:")


def shitaku():
    u"""4つのフォルダを作っておく。無ければ作るだけ。"""
    for d in (OTO_DIR, DOUGA_DIR, BUNKATSU_DIR, KAKUNIN_DIR, SONOTA_DIR):
        p = os.path.join(HERE, d)
        if not os.path.isdir(p):
            try:
                os.makedirs(p)
            except OSError:
                pass


def sagasu(name, *folders):
    u"""入力ファイルを探す。新しいフォルダ → いちばん上 の順。

    VOICEPEAK など、こちらで直せない道具は いちばん上に書き出すので、
    どちらにあっても拾えるようにしておく。
    """
    if os.path.isabs(name):
        return name
    for d in folders:
        p = os.path.join(HERE, d, name)
        if os.path.exists(p):
            return p
    return name


PLAN = os.path.join(SONOTA_DIR, u"画像割り当て.tsv")
IMGLIST = os.path.join(SONOTA_DIR, u"画像一覧.txt")
IMGPLAN = u"画像プラン.txt"
FIGDIR = u"図表"
LEAD = 0.12          # 字幕を声の何秒前に出すか
PLAN_FORMAT = 3
OVERLAY = u"画面表示.txt"
MITAME_FILE = u"見た目.txt"     # 下の MITAME(人物の逃げ道)と別物。名前がぶつかっていた
CATALOG = u"画像カタログ.txt"
EPMAP = u"話数マップ.txt"


# ---------------------------------------------------------------- 小道具
LOG = []          # 控えをとるとき、ここに文字がたまる
LOGGING = [False]


def say(msg):
    if LOGGING[0]:
        LOG.append(msg)
    try:
        print(msg)
    except UnicodeEncodeError:
        # 画面の文字コードでは出せない字がある。画面だけ諦めて、
        # ファイルの控えには正しい字が残るようにしておく。
        # 画面の文字コードに合わせて置きかえる。ascii に直すと
        # 置きかえ文字そのものが出せず、二度目の失敗になるため。
        enc = getattr(sys.stdout, "encoding", None) or "ascii"
        try:
            print(msg.encode(enc, "replace").decode(enc, "replace"))
        except Exception:
            print(msg.encode("ascii", "replace").decode("ascii", "replace"))
    except Exception:
        pass
    try:
        sys.stdout.flush()
    except Exception:
        pass


def log_start():
    """この先の表示を控えておく。"""
    del LOG[:]
    LOGGING[0] = True


def log_save(path):
    """控えをファイルに書く。

    PowerShell に画面の文字を渡して保存させると、文字コードの違いで
    日本語が全部こわれることがある。だから Python が自分で書く。
    """
    LOGGING[0] = False
    try:
        io.open(path, "w", encoding="utf-8-sig", newline="").write(
            u"\r\n".join(LOG) + u"\r\n")
        say(u"")
        say(u"%s に保存しました。これをチャットに貼ってください。" % path)
    except Exception as e:
        say(u"控えを保存できませんでした: %s" % e)


def die(msg):
    say(u"")
    say(u"[中断] " + msg)
    sys.exit(1)


def need(tool):
    p = shutil.which(tool)
    if not p:
        die(u"%s が見つかりません。PowerShellで  winget install --id Gyan.FFmpeg -e  を実行し、"
            u"ウィンドウを開き直してからもう一度お試しください。" % tool)
    return p


def run(cmd):
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if r.returncode != 0:
        say(r.stdout.decode("utf-8", "replace")[-3000:])
        die(u"ffmpeg がエラーを返しました。")
    return r.stdout


def _run_quiet(cmd):
    u"""並べて走らせる用。うまくいけば None、だめなら出力を返す。"""
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if r.returncode != 0:
        return r.stdout.decode("utf-8", "replace")
    return None


def run_soft(cmd):
    """失敗しても止めたくないとき用。うまくいったら True。"""
    try:
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    except Exception:
        return False
    return r.returncode == 0


def run_live(cmd):
    """進捗をそのまま画面に出したいとき用。"""
    r = subprocess.run(cmd)
    if r.returncode != 0:
        die(u"ffmpeg がエラーを返しました。")


def mmss(t):
    t = int(round(t))
    return u"%d:%02d" % (t // 60, t % 60)


def natkey(name):
    return [int(s) if s.isdigit() else s.lower() for s in re.split(r"(\d+)", name)]


# ---------------------------------------------------------------- 入力
def audio_duration(path):
    out = subprocess.run(
        [need("ffprobe"), "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", path],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT).stdout
    try:
        return float(out.decode("utf-8", "replace").strip().split()[0])
    except Exception:
        die(u"merged.wav の長さを読めませんでした。")


def parse_srt(path):
    """[(start, end, text), ...] を返す。"""
    raw = io.open(path, encoding="utf-8-sig", errors="replace").read()
    pat = re.compile(
        r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)")
    cues = []
    block = []
    for line in raw.replace("\r\n", "\n").split("\n") + [""]:
        if line.strip() == "":
            if block:
                head = None
                body = []
                for b in block:
                    m = pat.search(b)
                    if m and head is None:
                        head = m
                    elif head is not None:
                        body.append(b.strip())
                if head:
                    g = [int(x) for x in head.groups()]
                    st = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000.0
                    en = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000.0
                    cues.append((st, en, u" ".join([b for b in body if b])))
                block = []
        else:
            block.append(line)
    return cues


def ass_time(t):
    if t < 0:
        t = 0.0
    cs = int(round(t * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    sec, cs = divmod(cs, 100)
    return u"%d:%02d:%02d.%02d" % (h, m, sec, cs)


# 禁則処理用
NO_START = u"、。，．,.・：；:;？！?!ー〜…ぁぃぅぇぉっゃゅょゎァィゥェォッャュョヮヵヶ」』）］｝〉》"
NO_END = u"「『（［｛〈《"
STRONG = u"、。！？!?"
MEDIUM = u"」』）・…，．,."


def disp_len(text):
    """全角=1.0、半角=0.55 として見た目の長さを返す。"""
    n = 0.0
    for c in text:
        n += 0.55 if ord(c) < 0x2E80 else 1.0
    return n


def _ok_break(text, i):
    if i <= 0 or i >= len(text):
        return False
    if text[i] in NO_START:
        return False
    if text[i - 1] in NO_END:
        return False
    if text[i - 1].isdigit() or text[i].isdigit():   # 「第11|話」「19|歳」を割らない
        return False
    # カタカナの続きの途中では切らない。「ルー|デウス」のような
    # 名前の分断は、文字を少し小さくしてでも避ける。
    #
    # ■ ただし「・」のうしろは切ってよい（2026-10-15・ここが抜けていた）
    #
    # 「・」(U+30FB) は **カタカナの仲間**として並んでいる文字なので、
    # _kind がカタカナと答える。そのせいでこの行が
    # **「エリス・|ボレアス」の切れ目まで禁止**していた。
    # 名前の中でいちばん切ってよい場所が、いちばん強く禁止されていた。
    #
    # そうなると2行に収まる切り方が1つも無くなり、fit_to_box の
    # 最後の逃げ道（文字数で機械的に割る）に落ちる。実際に出ていたのは
    #
    #   貴族の娘エリス・ボレアス・グ / レイラットの家庭教師として、
    #
    # で、**「グ|レ」で割れたうえ、文字が 98px → 127px と大きくなっていた**
    # （逃げ道が幅から大きさを逆算するので、2行なら base より大きくなる）。
    # 正しくは「貴族の娘エリス・ボレアス・ / グレイラットの家庭教師として、」。
    #
    # なお折り返し検査.py はこれを v158 でも見つけられなかった。
    # **検査する場所の make_slideshow.py が10月11日のままだったから**で、
    # 写すようにした（メモリ58節）とたんに出てきた。
    if (_kind(text[i - 1]) == "kata" and _kind(text[i]) == "kata"
            and text[i - 1] not in MEDIUM and text[i - 1] not in STRONG):
        return False
    # 開きカギ括弧のすぐ後ろでは切らない(「地|下室 のような分断を防ぐ)
    for k in range(max(0, i - 4), i):
        if text[k] in u"「『（":
            return False
        if text[k] in u"」』）":
            break
    return True


def _break_score(text, i):
    c = text[i - 1]
    if c in STRONG:
        return 3
    if c in MEDIUM:
        return 2
    return 1


def _widths(text):
    acc = [0.0]
    for c in text:
        acc.append(acc[-1] + (0.55 if ord(c) < 0x2E80 else 1.0))
    return acc


def kind_of(c):
    u"""外から使うための別名（折り返し検査.py が使う）。"""
    return _kind(c)


def _kind(c):
    o = ord(c)
    if 0x3040 <= o <= 0x309F:
        return "hira"
    if 0x30A0 <= o <= 0x30FF:
        return "kata"
    if 0x4E00 <= o <= 0x9FFF or o == 0x3005:
        return "kanji"
    if o < 0x2E80:
        return "ascii"
    return "other"


# 「かな→漢字」のように語の変わり目らしいほど小さい。
#
# ここは一度まちがえていた。漢字＋漢字(0.60)を、ひらがな＋ひらがな(1.00)より
# 安いコストにしていたせいで、「直接」の真ん中で改行されていた。
# 熟語やカタカナ語の真ん中で切るのは、いちばんやってはいけない切り方なので、
# そこを大きくしてある。
_TRANS = {
    # 語の変わり目になりやすい（切ってよい）
    ("hira", "kanji"): 0.30, ("hira", "kata"): 0.30, ("hira", "ascii"): 0.35,
    ("kata", "kanji"): 0.45, ("ascii", "kanji"): 0.40,
    ("kanji", "kata"): 0.50, ("ascii", "kata"): 0.45,
    ("kanji", "ascii"): 0.45, ("kata", "ascii"): 0.45,
    # 送りがななど。切れることもあるが、あまり良くない
    ("kata", "hira"): 0.60, ("kanji", "hira"): 0.80, ("ascii", "hira"): 0.80,
    ("hira", "hira"): 1.00,
    # 語の真ん中になりやすい（切ってはいけない）
    ("kanji", "kanji"): 4.00,     # 直|接 / 年|表 / 処|刑
    ("kata", "kata"): 6.00,       # ルー|デウス のような、名前の途中
}


def _cut_penalty(text, i):
    """i の直前で改行したときの読みにくさ。小さいほど良い。"""
    sc = _break_score(text, i)
    if sc == 3:
        return 0.0
    if sc == 2:
        return 30.0
    return 120.0 * _TRANS.get((_kind(text[i - 1]), _kind(text[i])), 0.85)


def split_lines(text, budget, n, want_cost=False):
    """text を n 行に分ける最良の分け方。入らなければ None。"""
    acc = _widths(text)
    L = len(text)
    total = acc[L]
    if n == 1:
        if total > budget:
            return None
        return ([text], 0.0) if want_cost else [text]
    target = total / float(n)
    INF = float("inf")
    dp = [[INF] * (L + 1) for _ in range(n + 1)]
    back = [[0] * (L + 1) for _ in range(n + 1)]
    dp[0][0] = 0.0
    for k in range(1, n + 1):
        for i in range(1, L + 1):
            if k == n and i != L:
                continue
            for j in range(0, i):
                if dp[k - 1][j] == INF:
                    continue
                wl = acc[i] - acc[j]
                if wl > budget:
                    continue
                if j > 0 and not _ok_break(text, j):
                    continue
                cost = dp[k - 1][j] + abs(wl - target) ** 1.5
                if wl < budget * 0.30:
                    cost += 60.0
                if j > 0:
                    cost += _cut_penalty(text, j)
                if cost < dp[k][i]:
                    dp[k][i] = cost
                    back[k][i] = j
    if dp[n][L] == INF:
        return None
    cuts, i = [], L
    for k in range(n, 0, -1):
        j = back[k][i]
        cuts.append((j, i))
        i = j
    cuts.reverse()
    lines = [text[j:i] for (j, i) in cuts]
    return (lines, dp[n][L]) if want_cost else lines


def fit_lines(text, budget, max_lines):
    """budget に収まり、いちばん読みやすい折り返しを返す。"""
    text = u" ".join(text.split())
    best, best_sc = None, None
    for n in range(1, max_lines + 1):
        got = split_lines(text, budget, n, want_cost=True)
        if not got:
            continue
        lines, cost = got
        sc = cost + 45.0 * (n - 1)      # 行数は少ないほうが良いが、絶対ではない
        if best_sc is None or sc < best_sc:
            best, best_sc = lines, sc
    if best:
        return best
    total = disp_len(text)
    got = split_lines(text, total / float(max_lines) * 1.35, max_lines)
    return got or [text]


def wrap_ja(text, per_line, max_lines):
    return fit_lines(text, per_line, max_lines)


# 字幕の左右の余白（画面の幅に対する割合）。
#
# ■ 4% → 3% にした（2026-10-14・本人の指定）
#
# > 字幕の改行は二行までにしてください。見にくいです。
# > その代わり、横幅をもう少し広く使って大丈夫です。
#
# 1920 で 98px のとき、余白 4% だと 1行17文字（2行で34文字）。
# 3% にすると 1行18文字（2行で36文字）になり、左右の余白は 78px 残る。
# **フォントの大きさは変えない。** 変えると全部の動画の見た目が動くため。
JIMAKU_YOHAKU = [0.03]


def fit_to_box(text, usable, size, max_lines, yoko=1.0):
    """必ず usable(px) に収まる (行, 文字サイズ) を返す。

    ■ yoko = 横つぶし（2026-10-18・本人の指定「もう少し大きく」）

    1文字の幅が size ではなく size*yoko になる。縦の高さは size のまま。
    **高さが読みやすさなので、横を少しつぶせば「大きく」できる。**
    既定(1.0)のときの振る舞いは1つも変わらない。

    ■ 3行目を許すのをやめた（2026-10-14・本人の指定）

    > 字幕の改行は二行までにしてください。見にくいです。

    前は「行を増やして入れられないか試し、それでも無理なときだけ縮める」
    だったので、2行に入らない字幕が**黙って3行で出ていた**。
    いまは max_lines を超えたら、行を増やさず**縮めて**収める。
    くっつける上限（jimaku_ue）は2行で入る文字数に合わせてあるので、
    ふだんここで縮むことは無い。
    """
    text = u" ".join(text.split())
    if not text:
        return [text], size
    # 1) その大きさのまま、行数を増やして入るか
    for n in range(1, max_lines + 1):
        got = split_lines(text, usable / float(size * yoko), n)
        if got:
            return got, size
    # 2) 行は増やさない。入る大きさまで縮める（はみ出させない）
    n = max_lines
    best = split_lines(text, disp_len(text) / float(n) * 1.25, n)
    if not best:
        best = muri_ni_kiru(text, n)
    longest = max(disp_len(l) for l in best)
    # ■ ふだんより**大きく**なってはいけない（2026-10-15）
    #
    # ここは幅から大きさを逆算するので、行が短いと base を超える。
    # 実際に 98px の字幕が 127px で出ていた（上の「グ|レ」の例）。
    # 縮めるための逃げ道なので、上は base で止める。
    # つぶしているぶん、同じ幅に入る大きさは 1/yoko 倍になる
    return best, max(20, min(int(size), int(usable / (longest * yoko))))


def kiriyoi(text, i):
    u"""text[i-1] と text[i] の間で切ってよいか（言葉の途中でないか）。

    折り返し検査.py が「悪い継ぎ目」と呼ぶものと、同じ見方にしてあります。
    """
    if i <= 0 or i >= len(text):
        return False
    mae, ato = text[i - 1], text[i]
    if mae in STRONG or mae in MEDIUM:
        return True
    a, b = kind_of(mae), kind_of(ato)
    if a == "kanji" and b == "kanji":
        return False
    if a == "kata" and b == "kata":
        return False
    return True


def muri_ni_kiru(text, n):
    u"""どうしても入らないときの、最後の切り方（2026-10-14）

    前は長さだけで**等分**していました。そのため

        貴族の娘エリス・ボレアス・グ / レイラットの家庭教師として、

    のように、カタカナの名前の真ん中で切れることがありました
    （台本11本・字幕3467枚のうち2枚）。
    等分の位置から**近い順に、切ってよい所**をさがして切ります。
    上の例なら「ボレアス・」の後ろ（1文字ずらすだけ）で切れます。

    折り返しは「熟語を割らない」が、幅を使い切ることより上です。
    """
    out, nokori = [], text
    for k in range(n, 1, -1):
        hoshii = int(round(len(nokori) / float(k)))
        haba = max(1, len(nokori) // 4)          # ずらしすぎて片寄らせない
        ichi = None
        for d in range(0, haba + 1):
            for i in (hoshii - d, hoshii + d):
                if kiriyoi(nokori, i):
                    ichi = i
                    break
            if ichi is not None:
                break
        if ichi is None:
            ichi = max(1, min(hoshii, len(nokori) - 1))
        out.append(nokori[:ichi])
        nokori = nokori[ichi:]
    out.append(nokori)
    return out


def kiriyoi(text, i):
    u"""text[i-1] と text[i] の間で切ってよいか（言葉の途中でないか）。

    折り返し検査.py が「悪い継ぎ目」と呼ぶものと、同じ見方にしてあります。
    """
    if i <= 0 or i >= len(text):
        return False
    mae, ato = text[i - 1], text[i]
    if mae in STRONG or mae in MEDIUM:
        return True
    a, b = kind_of(mae), kind_of(ato)
    if a == "kanji" and b == "kanji":
        return False
    if a == "kata" and b == "kata":
        return False
    return True


def muri_ni_kiru(text, n):
    u"""どうしても入らないときの、最後の切り方（2026-10-14）

    前は長さだけで**等分**していました。そのため

        貴族の娘エリス・ボレアス・グ / レイラットの家庭教師として、

    のように、カタカナの名前の真ん中で切れることがありました
    （台本11本・字幕3467枚のうち2枚）。
    等分の位置から**近い順に、切ってよい所**をさがして切ります。
    上の例なら「ボレアス・」の後ろ（1文字ずらすだけ）で切れます。

    折り返しは「熟語を割らない」が、幅を使い切ることより上です。
    """
    out, nokori = [], text
    for k in range(n, 1, -1):
        hoshii = int(round(len(nokori) / float(k)))
        haba = max(1, len(nokori) // 4)          # ずらしすぎて片寄らせない
        ichi = None
        for d in range(0, haba + 1):
            for i in (hoshii - d, hoshii + d):
                if kiriyoi(nokori, i):
                    ichi = i
                    break
            if ichi is not None:
                break
        if ichi is None:
            ichi = max(1, min(hoshii, len(nokori) - 1))
        out.append(nokori[:ichi])
        nokori = nokori[ichi:]
    out.append(nokori)
    return out


def kaigyou_naosu(t):
    u"""名前の中の改行の書き方を \\N にそろえる。

    本人向けの説明には \\N と書いてありますが、実際の 画面表示_*.txt には
    小文字の \\n が 17か所まじっていました（こちらが書いたもの）。
    小文字のままだと、どこでも改行として扱われず、_esc が円記号だけ消すので
    画面には「シルフィエットn別れ方は」と n が出てしまいます。
    どちらで書いても同じ意味になるように、ここでそろえます。
    """
    return t.replace(u"\\n", u"\\N")


# ------------------------------------------------ 作品の章（おすすめ紹介の回）
#
# 本人の指定（2026-11-15・ラブコメ20選を見て）:
#
#   ① はじめにの章の絵は、動画内で紹介する作品群の中から。関係ない絵は出さない。
#      右上の「はじめに」は出さなくていい
#   ③「最初の作品は」等の作品が切り替わるシーンは、エフェクトで切り替える
#   ④ タイトルと制作会社を言うところは、公式画像＋下の帯に「制作：○○」「作品名」
#
# 作品の章は、右上の名前に「2014年冬」のような年と季がある章（107-3）。
SAKUHIN_SHOU_RE = re.compile(u"\\d{4}年(春|夏|秋|冬)")
MUDAI = u"－"                 # 3列目がこれの章は、右上に何も出さない（章カードも出さない）
ZEN_SAKUHIN = u"＊全作品"       # 4列目がこれの章は、その回で紹介する作品フォルダぜんぶ
DAIJI = [True]                # 作品の頭の1文を「題字の画面」にするか（演出.txt）
# ■ おすすめ紹介の回は、無職転生のための段を通らない（2026-11-17・本人の指定）
#
#   > 毎回無職転生を見る必要はないです。おすすめアニメ紹介の動画作成では前まで
#   > 無職転生特化でやっていた作業の内、必要のないものは排除して、最低限のことだけを
#   > 行ってください
#
#   本人のログ（v195）には、絵の説明（画像カタログ）・話数マップ・挨拶のロキシー・
#   #アイシャ #ノルン（当て方.txt から写った言葉）が毎回出ていた。おすすめ紹介の絵には
#   1枚ごとの説明が1枚も無いので、**どれも1枚も当たらない。** 出すのは知らせだけだった。
#   作品の章（右上に「2014年冬」）がある回を「おすすめ紹介の回」とし、
#     使わない … 画像カタログ・話数マップ・タグだけの行・当て方.txt・挨拶の絵・おまかせ.txt
#     使う    … その作品のフォルダの絵・公式画像（#公式）・手で書いた絵・差し替え.txt
#   採点（miru_kekka）と 直す.py も、説明を見る道具なので回さない（その他/_おすすめ.txt を見て
#   メニューが飛ばす）。代わりに「どの章もその作品の絵だけか」をここで数えて出す。
OSUSUME = [False]
# 本人の選び.txt の行（選び直しを学ぶ・2026-11-21）。main が読み、assign_images が使う。None なら学ばない
MANABI = [None]
MANABI_NA = u"本人の選び.txt"          # 置き場所は その他（99_確認不要/その他）。Prepare がパックから写す
OSUSUME_JIRUSHI = u"_おすすめ.txt"     # その他/ に置く。メニューが採点と直す.py を飛ばす目印


def fol_ate(want, folders):
    u"""書かれた作品名・話数名を、実際のフォルダ名の並びに直す。

    ■ ぴったり同じ名前があれば、**それだけ**を使う（2026-11-11）
    本人のフォルダには「七つの大罪」と「sin 七つの大罪」が両方あり、部分一致で全部入れると
    **別の作品の絵まで対象に入る。** ぴったりが無いときだけ部分一致で探す。
    （assign_images の中と、おすすめ紹介の回の数え直しで、同じ当て方を使うために外へ出した）
    """
    out2 = []
    for w in (want or []):
        if not w:
            continue
        pittari = [f for f in folders if w == f]
        for f in (pittari or [f for f in folders if w in f]):
            if f not in out2:
                out2.append(f)
    return out2


def osusume_matome(chaps, images):
    u"""おすすめ紹介の回で、**この回で使う作品の絵だけ**を並べる。

    前は 329フォルダ・13345枚をぜんぶ並べていた（本人のログの半分がそれだった）。
    """
    folders = sorted(set(k.split(u"/")[0] for k in images if u"/" in k))
    say(u"おすすめ紹介の回です。無職転生のための段（画像カタログ・話数マップ・挨拶の絵・"
        u"採点）は通りません。")
    say(u"この回で使う作品の絵:")
    mita = set()
    for (_k, t, eps) in chaps:
        if not wa_sakuhin_shou(t) or not eps:
            continue
        na = u" / ".join(eps)
        if na in mita:
            continue
        mita.add(na)
        fs = fol_ate(eps, folders)
        if not fs:
            say(u"    %-28s フォルダがありません" % na)
            continue
        n = sum(1 for k in images if u"/" in k and k.split(u"/")[0] in fs)
        say(u"    %-28s %3d枚%s" % (na, n, u"（フォルダ %d個: %s）" % (len(fs), u" / ".join(fs))
                                      if len(fs) > 1 or fs[0] != na else u""))


def osusume_kakunin(rows, chaps, images):
    u"""作品の章に、**その作品ではない絵**が入っていないか数える（採点の代わり）。

    戻り値: [(行の番号, 絵, 字幕)]。無地・章カードは数えない。
    """
    folders = sorted(set(k.split(u"/")[0] for k in images if u"/" in k))
    shou = shou_no_wasuu(rows, chaps)
    soto = []
    for i, (_du, img, tx) in enumerate(rows):
        if not shou[i] or not img or img == MUJI or img.startswith(u"@@") or u"/" not in img:
            continue
        fs = fol_ate(shou[i].split(u" / "), folders)
        # フォルダの無い作品の章（無地のはず）に絵があるのも「別の作品の絵」（2026-11-18）
        # 前は fs が空の章を飛ばしていて、IS の章のニセコイの絵を数えなかった
        if img.split(u"/")[0] not in fs:
            soto.append((i, img, tx))
    return soto


def wa_sakuhin_shou(title):
    u"""その章が作品の章か（右上の名前に年と季がある）。"""
    return bool(SAKUHIN_SHOU_RE.search(title or u""))


def bun_atama(texts, i):
    u"""i 番目の字幕が入っている**文の頭**の番号。

    「続いての作品は、」「アマガミSS、」「制作は○○。」は1つの文。
    鍵（作品名）が当たるのは2枚目だが、場面が変わるのは1枚目から。
    前の字幕が「。」「！」「？」で終わっている所まで戻る。空の行（章カード）でも止まる。
    """
    while i > 0:
        mae = (texts[i - 1] or u"").strip()
        if not mae or mae.endswith((u"。", u"！", u"？", u"!", u"?")):
            break
        i -= 1
    return i


def shou_atama(texts, i, title):
    u"""章の頭の番号。**作品の章だけ**、鍵の当たった字幕からその文の頭まで戻す。

    章の頭を数える所は5つある（右上の名前・絵のフォルダ・章カード・演出・一覧）。
    1つでも別の数え方をすると、絵は変わったのに右上は前の作品、になる。
    **5つともここを通す。**（無職転生の章は今までどおり。鍵の当たった字幕が頭）
    """
    return bun_atama(texts, i) if wa_sakuhin_shou(title) else i


def load_overlay(path):
    """左上の引用と、右上のチャプターを読む。"""
    credit, chaps = u"", []
    for line in io.open(path, encoding="utf-8-sig", errors="replace").read().replace("\r\n", "\n").split("\n"):
        if not line.strip() or line.lstrip().startswith(u"#"):
            continue
        c = [x.strip() for x in line.split(u"\t")]
        c = [x for x in c if x != u""]
        if len(c) >= 2 and c[0] in (u"引用", u"credit"):
            credit = c[1]
        elif len(c) >= 3 and c[0] in (u"章", u"chapter"):
            # 4列目は「この章はアニメの何話の内容か」。カンマ区切りで複数可。
            # 絵をその話数から選ぶのと、章カードの絵を選ぶのに使います。
            # ■ 区切りは半角の「,」だけ（2026-11-15）。全角の「、」は**題名の一部**。
            #   「転生したら第七王子だったので、気ままに魔術を極めます」が2つに割れていた。
            #   1作品の章では両方とも同じフォルダに部分一致して気づかなかったが、
            #   ＊全作品 で並べたら「話数マップに無いフォルダ: 気ままに魔術を極めます」と出た。
            eps = [x.strip() for x in c[3].split(u",")
                   if x.strip()] if len(c) >= 4 else []
            chaps.append((c[1], kaigyou_naosu(c[2]), eps))
    # ■ ＊全作品 ＝ その回で紹介する作品フォルダぜんぶ（2026-11-15・本人の指定）
    #   はじめに・おわりにの絵を、紹介する作品の中から出すための書き方。
    #   作品を入れ替えても、ここは書きかえなくてよい（名前を並べると必ず古くなる）。
    zen = []
    for (_k, t, eps) in chaps:
        if wa_sakuhin_shou(t):
            for e in eps:
                if e != ZEN_SAKUHIN and e not in zen:
                    zen.append(e)
    chaps = [(k, t, (zen if ZEN_SAKUHIN in eps else eps)) for (k, t, eps) in chaps]
    return credit, chaps


def load_chosaku(path):
    u"""著作権.txt を読む。  作品フォルダ名 <タブ> ©表記

    本人の指定（2026-11-15）:
      「画面左上にある字幕について、ここは使用している作品の引用元を記載する。
        ニセコイの画像を使用している場合は ©古味直志/集英社・アニプレックス・MBS」

    **章ではなく、いま出ている絵のフォルダ**で決める。はじめにの章では
    いろいろな作品の絵が出るので、章ごとに1つでは合わない。
    """
    out = {}
    if not path or not os.path.exists(path):
        return out
    for line in io.open(path, encoding="utf-8-sig", errors="replace") \
            .read().replace("\r\n", "\n").split("\n"):
        if not line.strip() or line.lstrip().startswith(u"#") or u"\t" not in line:
            continue
        k, v = line.split(u"\t", 1)
        k, v = k.strip(), v.strip()
        if k and v and v not in (u"？", u"?"):
            out[k] = v
    return out


def chosaku_hiku(tbl, fol):
    u"""フォルダ名から ©表記。ぴったり、無ければ部分一致（@@話数 と同じ当て方）。"""
    if not tbl or not fol:
        return u""
    if fol in tbl:
        return tbl[fol]
    for k in sorted(tbl, key=len, reverse=True):
        if k in fol or fol in k:
            return tbl[k]
    return u""


def load_shou_credit(path):
    u"""章の行の5列目＝その章のあいだだけ左上に出す引用元。

    おすすめアニメ紹介の回は、1本で20作品を渡ります。
    1社だけ書くことができないので、章ごとに出し分けます。
    返すのは章と同じ並び・同じ数の一覧。空の章は「」。

    load_overlay は空の列を捨てるので、ここでは**捨てずに**数えます。
    """
    out = []
    for line in io.open(path, encoding="utf-8-sig", errors="replace") \
            .read().replace("\r\n", "\n").split("\n"):
        if not line.strip() or line.lstrip().startswith(u"#"):
            continue
        c = line.split(u"\t")
        if c and c[0].strip() in (u"章", u"chapter"):
            out.append(c[4].strip() if len(c) >= 5 else u"")
    return out


TARINAI = []        # 足りない設定。最後にまとめて出し、一覧.txt にも残す。


def kakete_iru(a, mi_aru, ov_aru, credit, chaps, spans):
    u"""指定したはずの設定が抜けていないか調べる。

    ここが黙っていたせいで、老デウス以外の動画が
    引用も章もフォント指定も無いまま出来上がっていた。
    足りないものは必ず名前で言う。
    """
    n = []
    if not mi_aru:
        n.append(u"見た目.txt が無い（フォントと文字の大きさが既定のまま）")
    if not ov_aru:
        n.append(u"画面表示.txt が無い（左上の引用と右上の章が出ない）")
    else:
        if not credit:
            n.append(u"画面表示.txt に「引用」の行が無い（左上が空のまま）")
        if not chaps:
            n.append(u"画面表示.txt に「章」の行が無い（右上が空のまま）")
        elif not spans:
            n.append(u"章のキーワードが台本に1つも当たらない（右上が空のまま）")
    if not os.path.exists(a.imageplan):
        n.append(u"画像プラン.txt が無い（絵が字幕の中身に合わない）")
    return n


def font_shirabe(font):
    u"""フォントが入っていなければ、足りないものとして返す。"""
    if font_aru(font) is False:
        return [u"フォント「%s」が入っていない（別のフォントで描かれています）" % font]
    return []


MITAME_KITEI = {
    u"フォント": u"Yu Gothic UI",
    u"字幕の大きさ": 12.0, u"字幕の1行": 0.0, u"字幕の行数": 2.0,
    # 声の途中に落ちた切れ目を消すときだけ使う上限（0 なら 2行ぶんの1.22倍）。
    # **ここに無いキーは load_mitame が黙って落とす。** 一度それで
    # 「見た目.txt に書いたのに効かない」をやっているので、必ず足す。
    u"字幕のつなぐ上限": 0.0,
    # 動画ぜんぶで大きさを1つにそろえるか（はい/いいえ）
    u"字幕の大きさをそろえる": u"はい",
    u"字幕の横つぶし": 92.0,
    u"動きの細かさ": 3.0,
    u"字幕の色": u"FFFFFF", u"字幕のふち色": u"000000", u"字幕のふち": 0.115,
    u"字幕の最短": 0.0, u"同じ絵の上限": 3.0, u"書き出しの速さ": u"veryfast",
    u"引用の大きさ": 38.0, u"引用の色": u"FFFFFF",
    u"章の大きさ": 24.0, u"章の色": u"FFFFFF",
    # 絵をゆっくり横に動かす（はい/いいえ）と、そのための拡大率
    u"画像を動かす": u"はい", u"画像の拡大": 1.10, u"動きの速さ": 0.75,
    # 速さを決める基準の尺（秒）。これより長く映る絵は、この秒数で端まで動いて止まる
    u"動きの基準の秒数": 4.0,
    # 字幕の下の余白（画面の高さに対する割合）。0.062 が前の位置
    u"字幕の下の余白": 0.03,
    # 長く映る絵の拡大の上限（2026-11-18）。ここに無いと見た目.txt に書いても落ちる
    u"動きの拡大の上限": 1.45,
    # オープニングから本編へのつなぎ（2026-11-18・本人の指定）。白 / 黒 / なし と片側の秒数
    u"オープニングのつなぎ": u"白", u"オープニングのつなぎの秒数": 0.5,
    # 字幕の色分け（2026-12-29・本人の指定）。基本は白のまま、必要な言葉だけ色を変える。
    # フォント・文字の大きさ・折り返しは変えない（色の印を入れるのは折り返したあと）
    u"字幕の色分け": u"はい",
    u"色分けの名前の色": u"FFF36B",
    u"色分けの可愛いの色": u"FFA8D8",
    u"色分けの可愛いの言葉": u"ニヤニヤ|にやけて|にやけが|ニヤけて|頬がゆるみ|照れくさく|キュン|甘酸っぱい|甘酸っぱさ|ドキッと|微笑ましく|微笑ましい",
    u"色分けの驚きの色": u"FF8A80",
    u"色分けの驚きの言葉": u"いきなり|まさか|衝撃|最悪|突然|驚愕",
    u"色分けの切ないの色": u"9FD8FF",
    u"色分けの切ないの言葉": u"切なさ|切ない|切なく|涙|泣ける|泣いて|泣かせ",
}


def load_mitame(path):
    u"""見た目.txt を読む。フォント・文字の大きさ・色。

    無くても既定値で動くが、「無い」ことは呼び出し側に伝える。
    黙って既定で作ってしまうと、指定したはずの見た目が消えるため。
    """
    mi = dict(MITAME_KITEI)
    if not os.path.exists(path):
        return mi, False
    for line in io.open(path, encoding="utf-8-sig", errors="replace").read() \
            .replace("\r\n", "\n").split("\n"):
        t = line.strip()
        if not t or t.startswith(u"#") or u"\t" not in t:
            continue
        c = [x.strip() for x in t.split(u"\t") if x.strip()]
        if len(c) < 2 or c[0] not in mi:
            continue
        if isinstance(MITAME_KITEI[c[0]], float):
            try:
                mi[c[0]] = float(c[1])
            except ValueError:
                pass
        else:
            mi[c[0]] = c[1]
    return mi, True


def font_aru(name):
    u"""そのフォントが本当に入っているか調べる。

    入っていないと libass は黙って別のフォントで描く。
    「フォントの指定が無視された」に見える原因がこれなので、先に言う。
    分からないときは None を返し、何も言わない（嘘の警告を出さないため）。
    """
    if not name:
        return None
    try:
        if os.name == "nt":
            try:
                import winreg
            except ImportError:
                import _winreg as winreg
            mise = name.lower()
            for hive, key in (
                    (winreg.HKEY_LOCAL_MACHINE,
                     r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"),
                    (winreg.HKEY_CURRENT_USER,
                     r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts")):
                try:
                    k = winreg.OpenKey(hive, key)
                except OSError:
                    continue
                i = 0
                while True:
                    try:
                        nm = winreg.EnumValue(k, i)[0]
                    except OSError:
                        break
                    i += 1
                    if mise in nm.lower():
                        winreg.CloseKey(k)
                        return True
                winreg.CloseKey(k)
            return False
        fc = shutil.which("fc-list")
        if not fc:
            return None
        out = subprocess.run([fc, ":family"], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL).stdout
        return name.lower() in out.decode("utf-8", "replace").lower()
    except Exception:
        return None


def ass_iro(rrggbb, kitei=u"FFFFFF"):
    u"""RRGGBB を ASS の &H00BBGGRR に直す。書き方が変でも既定に戻す。"""
    s = (rrggbb or u"").strip().lstrip(u"#").upper()
    if len(s) != 6 or any(ch not in u"0123456789ABCDEF" for ch in s):
        s = kitei
    return u"&H00%s%s%s" % (s[4:6], s[2:4], s[0:2])


def chapter_spans(cues, chaps, total):
    """キーワードが最初に出てくるキューを、その章の開始にする。"""
    marks = []
    used = set()
    hon = [c[2] for c in cues]
    for (key, title, _eps) in chaps:
        for i, (st, _en, tx) in enumerate(cues):
            if i in used or key not in tx:
                continue
            marks.append([cues[shou_atama(hon, i, title)][0], title])
            used.add(i)
            break
    marks.sort(key=lambda m: m[0])
    if marks and marks[0][0] > 0.05:
        marks[0][0] = 0.0
    spans = []
    for i, (st, title) in enumerate(marks):
        en = marks[i + 1][0] if i + 1 < len(marks) else total
        if en > st:
            spans.append((st, en, title))
    return spans


def _esc(t):
    return t.replace(u"\\", u"").replace(u"{", u"(").replace(u"}", u")")


# ■ 字幕の色分け（2026-12-29・本人の指定）
#
#   > 文字の見やすさ重視の色使いで、基本は今のまま、必要なところだけ色変える感じで、
#   > フォントや文字の大きさは必ずそのまま固定にしてください。
#
#   ・色を変えるのは**言葉だけ**（行ぜんぶは染めない）。白い字幕・黒いふちはそのまま
#   ・名前 … 物語の段落の「主人公、○○」「ヒロイン、○○」の正式名を、動画の中で**初めて出たときだけ**
#   ・雰囲気 … 可愛い・驚き・切ないの言葉（見た目.txt）。**1つの字幕に1か所まで**
#   ・大きさ・フォント・動きは付けない（\fs \fn \fscx \t を書かない）。色の印は折り返しの**あと**に
#     入れるので、折り返しの位置も変わらない
#   ・色は黒いふちの上で読める明るい色（黒との明るさの差が9倍以上）
#   ・同じ文の字幕が2枚続くとき（絵が2枚）は、2枚目も同じ色にする（途中で色が消えない）
IROWAKE_SHURUI = ((u"可愛い", u"色分けの可愛いの色", u"色分けの可愛いの言葉"),
                  (u"驚き", u"色分けの驚きの色", u"色分けの驚きの言葉"),
                  (u"切ない", u"色分けの切ないの色", u"色分けの切ないの言葉"))


def _iro_tag(rrggbb, kitei):
    u"""RRGGBB を字幕の中の色の印（&HBBGGRR&）に直す。"""
    return u"&H%s&" % ass_iro(rrggbb, kitei)[4:]


def irowake_junbi(mi, texts):
    u"""色分けの下ごしらえ。いいえ なら None（何もしない）。"""
    mi = mi or dict(MITAME_KITEI)
    if (mi.get(u"字幕の色分け") or u"いいえ").strip() != u"はい":
        return None
    # 名前は「物語は」で始まる段落からだけ読む（hito_jisho と同じ）。字幕は段落が分かれているので、
    # 「物語は」で始まる字幕から「。」で終わる字幕までをつなげる。ほかの段落から読むと、
    # ニセコイの締め「主人公の親友ポジまで完備されており」を名前にしてしまう（2026-12-29）
    monogatari, naka, buf = [], False, []
    for t in texts:
        if t.startswith(u"物語は"):
            naka, buf = True, []
        if naka:
            buf.append(t)
            if t.rstrip().endswith((u"。", u"！", u"？")):
                monogatari.append(u"".join(buf))
                naka = False
    namae = []
    for p in monogatari:
        for m in HITO_PAT.finditer(p):
            n = m.group(2)
            if len(n) >= 2 and n not in namae and n not in HITO_DE_NAI:
                namae.append(n)
    kotoba = []
    for (_na, k_iro, k_kotoba) in IROWAKE_SHURUI:
        ws = [x.strip() for x in (mi.get(k_kotoba) or u"").split(u"|") if x.strip()]
        if ws:
            pat = re.compile(u"|".join(re.escape(x) for x in sorted(ws, key=len, reverse=True)))
            kotoba.append((_iro_tag(mi.get(k_iro), u"FFFFFF"), pat))
    return {u"kihon": _iro_tag(mi.get(u"字幕の色"), u"FFFFFF"),
            u"namae": namae,
            u"namae_iro": _iro_tag(mi.get(u"色分けの名前の色"), u"FFF36B"),
            u"kotoba": kotoba, u"mita": set(), u"mae": (None, None)}


def irowake(lines, ctx, tx):
    u"""折り返したあとの行に、色の印を入れる。文字は1つも足さない・消さない。"""
    if not ctx:
        return lines
    if ctx[u"mae"][0] == tx:
        return list(ctx[u"mae"][1])
    spans = []
    for n in ctx[u"namae"]:
        if n in ctx[u"mita"]:
            continue
        for i, l in enumerate(lines):
            j = l.find(n)
            if j >= 0:
                spans.append((i, j, j + len(n), ctx[u"namae_iro"]))
                ctx[u"mita"].add(n)
                break
    best = None
    for (iro, pat) in ctx[u"kotoba"]:
        for i, l in enumerate(lines):
            m = pat.search(l)
            if m and (best is None or (i, m.start()) < (best[0], best[1])):
                best = (i, m.start(), m.end(), iro)
    if best and not any(s[0] == best[0] and s[1] < best[2] and best[1] < s[2] for s in spans):
        spans.append(best)
    out = list(lines)
    for i in sorted(set(s[0] for s in spans)):
        l, pos, parts = lines[i], 0, []
        for (_i, a, b, iro) in sorted([s for s in spans if s[0] == i], key=lambda s: s[1]):
            if a < pos:
                continue
            parts.append(l[pos:a])
            parts.append(u"{\\c%s}%s{\\c%s}" % (iro, l[a:b], ctx[u"kihon"]))
            pos = b
        parts.append(l[pos:])
        out[i] = u"".join(parts)
    ctx[u"mae"] = (tx, out)
    return out


def write_ass(cues, path, w, h, font, size, per_line, max_lines,
              credit=u"", chapters=None, total=0.0, safe_bottom=0.062,
              hook_until=0.0, mi=None, cards=None, hidari=0.5,
              daiji=None, daiji_iro=u"FFF36B"):
    # 文字の大きさは「短いほうの辺」を基準にする。
    # 高さ基準にすると、縦動画(1080x1920)で字幕が倍の大きさになってしまう。
    mi = mi or dict(MITAME_KITEI)
    base = min(w, h)
    side = int(w * JIMAKU_YOHAKU[0])
    usable = w - side * 2 - size * 0.25      # フチの太さぶん余裕を見る
    # ■ 字幕の大きさを、動画ぜんぶで1つにそろえる（2026-10-18・本人の指定）
    #
    # > 字幕の文字の大きさを一定してください。
    # > 今は文字数が多いと小さくなっています。
    #
    # そのとおりで、fit_to_box は2行に入らない字幕だけ縮めていた。
    # 本人の第6回を数えたら、98px で**7枚が縮んでいた**
    # （うち2枚はつないだぶん、残り5枚は台本の長い行）。
    # 1枚ごとに大きさが変わるので、見ていて落ち着かない。
    #
    # ■ 「大きいほうに合わせて幅を広げる」はもう出来ない
    #
    # > 横幅は画像の横幅の90%まで広げてもOKです
    #
    # ありがたいが、**いますでに 94% 使っている**（余白は片側3%）。
    # 90% はいまより狭い。だから幅では解けない。
    #
    #   98px で 43文字 を2行に入れるには 1行22文字 ＝ 2156px 必要。
    #   画面は 1920px しかない。
    #
    # ■ だから「ぜんぶが縮まずに入る、いちばん大きい大きさ」を1つ選ぶ
    #
    # 本人の第6回（いちばん長い字幕 43文字）での実測:
    #
    #   98px … 縮む字幕 7枚      81px … 縮む字幕 0枚（1行22文字・2行44文字）
    #   93px …           6枚      83px …           1枚
    #   86px …           4枚
    #
    # → 81px を選ぶ。**ぜんぶ同じ大きさになる。**
    # 98px に戻したいときは、縮める原因になっている字幕を台本で短くする。
    # どれが原因かは、下で名前を出す。
    # 題字の画面のあいだは、ふつうの字幕を出さない（下の帯に 制作 と 作品名 を出す）
    daiji = list(daiji or [])

    def daiji_naka(t):
        return any(d0 - 0.001 <= t < d1 - 0.001 for (d0, d1, _a, _b) in daiji)
    honbun = [(st, en, _esc(tx)) for (st, en, tx) in cues
              if (tx or u"").strip() and not daiji_naka(st)]
    soroeru = (mi.get(u"字幕の大きさをそろえる") or u"はい") not in (u"いいえ", u"no")
    # 横つぶし。70〜100% だけ許す（それ以上つぶすと読めない）
    tsubushi = max(70.0, min(100.0, float(mi.get(u"字幕の横つぶし") or 100.0))) / 100.0
    hitotsu = size
    kimeta = []
    if soroeru and honbun:
        for kouho in range(int(size), 19, -1):
            room2 = w - side * 2 - kouho * 0.25
            komaru = [tx for (st2, _e2, tx) in honbun
                      if st2 >= hook_until - 0.01
                      and fit_to_box(tx, room2, kouho, max_lines,
                                     tsubushi)[1] != kouho]
            if kouho == int(size):
                # **元の大きさを塞いでいる字幕**を覚えておく。
                # ひとつ下(hitotsu+1)で困った字幕ではない ──
                # そちらを短くしても 1px 上がるだけで、元には戻らない。
                # 「短くすれば元の大きさに戻せます」と言う以上、
                # 名前を出すのは元の大きさを塞いでいる字幕でなければならない。
                kimeta = komaru
            if not komaru:
                hitotsu = kouho
                break
        else:
            hitotsu = 20
        if hitotsu != size:
            say(u"字幕の大きさを %dpx にそろえました（%dpx だと %d枚が縮むため）"
                % (hitotsu, size, len(kimeta)))
            if kimeta:
                say(u"  この %d枚を台本で短くすると、%dpx に戻せます:"
                    % (len(kimeta), size))
                for tx in sorted(kimeta, key=lambda t: -disp_len(t))[:5]:
                    say(u"    %.0f文字  「%s」" % (disp_len(tx), tx))
                if len(kimeta) > 5:
                    say(u"    （ほか %d枚）" % (len(kimeta) - 5))
                room3 = w - side * 2 - size * 0.25
                say(u"    %dpx で2行に入るのは %d文字までです。"
                    % (size, max(8, int(room3 / float(size))) * max_lines))
        else:
            say(u"字幕の大きさは %dpx でそろっています（縮む字幕はありません）" % size)

    if not per_line:
        per_line = max(8, int(usable / float(hitotsu * tsubushi)))
    csize = max(16, int(round(base / max(6.0, mi[u"引用の大きさ"]))))   # 左上の引用
    chsize = max(20, int(round(base / max(6.0, mi[u"章の大きさ"]))))    # 右上の章
    pad = int(h * 0.022)
    fuchi = max(0.0, min(0.4, mi[u"字幕のふち"]))
    iro = {u"Def": ass_iro(mi[u"字幕の色"]), u"Hook": ass_iro(mi[u"字幕の色"]),
           u"Credit": ass_iro(mi[u"引用の色"]), u"Chap": ass_iro(mi[u"章の色"])}
    fuchi_iro = ass_iro(mi[u"字幕のふち色"], u"000000")

    def style(name, fname, fsize, align, ml, mr, mv):
        # ScaleX は字幕(Def/Hook)だけつぶす。
        # 左上の引用と右上の章タイトルは幅に困っていないので 100 のまま。
        sx = int(round(tsubushi * 100)) if name in (u"Def", u"Hook") else 100
        return (u"Style: %s,%s,%d,%s,&H000000FF,%s,&H78000000,-1,0,0,0,"
                u"%d,100,0,0,1,%.1f,%.1f,%d,%d,%d,%d,1"
                % (name, fname, fsize, iro.get(name, u"&H00FFFFFF"), fuchi_iro,
                   sx, max(3.0, fsize * fuchi),
                   max(1.0, fsize * 0.035), align, ml, mr, mv))

    head = [
        u"[Script Info]",
        u"ScriptType: v4.00+",
        u"PlayResX: %d" % w,
        u"PlayResY: %d" % h,
        u"WrapStyle: 0",
        u"ScaledBorderAndShadow: yes",
        u"YCbCr Matrix: TV.709",
        u"",
        u"[V4+ Styles]",
        u"Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        u"BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        u"BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        # そろえた大きさを Style そのものに入れる。
        # 1行ごとに {\fs..} を付けると、字幕の数だけ上書きが並んで読みにくい。
        style(u"Def", font, hitotsu, 2, side, side, int(h * safe_bottom)),
        style(u"Credit", font, csize, 7, int(w * 0.012), int(w * 0.012), pad),
        style(u"Chap", font, chsize, 9, int(w * 0.012), int(w * 0.012), pad),
        # ショートの冒頭に出す一言。画面の真ん中に大きく置く
        style(u"Hook", font, int(size * 1.35), 5, side, side, 0),
        # 章タイトルのカード。右半分の真ん中に置く
        style(u"Card", font, int(size * 1.15), 5,
              int(w * hidari) + int(w * 0.02), int(w * 0.02), 0),
        # 題字の画面の帯に出す字（作品名・制作）。位置は1行ずつ \pos で決める
        style(u"Daiji", font, size, 5, 0, 0, 0),
        style(u"Obi", font, 20, 7, 0, 0, 0),
        u"",
        u"[Events]",
        u"Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]

    body = []
    if credit and total > 0:
        # credit は 1本の文字列（ずっと同じ）か、
        # (始まり, 終わり, 文字) の一覧（章ごとに出し分ける）。
        if isinstance(credit, (list, tuple)):
            for (cst, cen, ctx) in credit:
                if ctx:
                    body.append(u"Dialogue: 1,%s,%s,Credit,,0,0,0,,%s"
                                % (ass_time(cst), ass_time(cen), _esc(ctx)))
        else:
            body.append(u"Dialogue: 1,%s,%s,Credit,,0,0,0,,%s"
                        % (ass_time(0.0), ass_time(total), _esc(credit)))
    chw = max(6, int((w * 0.46) / float(chsize)))
    for (st, en, title) in (chapters or []):
        if (title or u"").strip() == MUDAI:
            continue              # 右上に何も出さない章（はじめに）
        # 題字の画面のあいだは右上を出さない（本人の見本どおり。出るのは公式画像と下の帯だけ）
        for (d0, d1, _a, _b) in daiji:
            if d0 - 0.01 <= st < d1:
                st = d1
        if en <= st:
            continue
        lines = []
        for part in _esc(title.replace(u"\\N", u"\x00")).split(u"\x00"):
            if part.strip():
                lines.extend(wrap_ja(part.strip(), chw, 2))
        body.append(u"Dialogue: 1,%s,%s,Chap,,0,0,0,,%s"
                    % (ass_time(st), ass_time(en), u"\\N".join(lines[:3])))

    # 章タイトルのカード。右半分に、折り返して置く。
    #
    # 幅で折り返すだけだと、長い章の名前が右半分からはみ出します
    # (「オルステッドが二百年を百回くり返したという説の検証」で実際にはみ出した)。
    # 字幕と同じ fit_to_box を使い、入らなければ文字のほうを小さくします。
    cardsz = int(size * 1.15)
    cardroom = w * (1.0 - hidari) - w * 0.04 - cardsz * 0.25
    for (st, en, title) in (cards or []):
        gyou, fs = [], cardsz
        for part in _esc(title.replace(u"\\N", u"\x00")).split(u"\x00"):
            if not part.strip():
                continue
            lines, sz = fit_to_box(part.strip(), cardroom, cardsz, 3)
            gyou.extend(lines)
            fs = min(fs, sz)
        if not gyou:
            continue
        pre = u"{\\fs%d}" % fs if fs != cardsz else u""
        body.append(u"Dialogue: 2,%s,%s,Card,,0,0,0,,%s%s"
                    % (ass_time(st), ass_time(en), pre, u"\\N".join(gyou[:4])))

    # ■ 題字の画面の帯（本人の見本：下に黄色い帯・上の行に「制作：○○」・帯の中に作品名）
    if daiji:
        ox0, ox1 = int(w * 0.125), int(w * 0.895)
        oy1 = h + int(h * 0.03)              # 下は画面の外まで（下の角は見せない）
        oy0 = int(h * 0.885)
        rr = int(h * 0.035)
        bgr = re.sub(u"[^0-9A-Fa-f]", u"", daiji_iro or u"")[:6].upper() or u"FFF36B"
        bgr = bgr[4:6] + bgr[2:4] + bgr[0:2]
        zu = (u"m %d %d l %d %d b %d %d %d %d %d %d l %d %d l %d %d l %d %d "
              u"b %d %d %d %d %d %d"
              % (ox0 + rr, oy0, ox1 - rr, oy0,
                 ox1, oy0, ox1, oy0, ox1, oy0 + rr,
                 ox1, oy1, ox0, oy1, ox0, oy0 + rr,
                 ox0, oy0, ox0, oy0, ox0 + rr, oy0))
        haba = (ox1 - ox0) - size * 0.6
        for (d0, d1, seisaku, sakuhin) in daiji:
            body.append(u"Dialogue: 0,%s,%s,Obi,,0,0,0,,{\\an7\\pos(0,0)\\bord0\\shad0"
                        u"\\1c&H%s&\\1a&H10&\\p1}%s{\\p0}"
                        % (ass_time(d0), ass_time(d1), bgr, zu))
            l1, f1 = fit_to_box(_esc(sakuhin), haba, int(size * 1.02), 1)
            body.append(u"Dialogue: 1,%s,%s,Daiji,,0,0,0,,{\\an5\\pos(%d,%d)\\fs%d}%s"
                        % (ass_time(d0), ass_time(d1), w // 2,
                           int((oy0 + h) / 2.0) - int(h * 0.004), f1,
                           u"".join(l1)))
            if seisaku:
                l2, f2 = fit_to_box(u"制作：" + _esc(seisaku), haba, int(size * 0.86), 1)
                body.append(u"Dialogue: 1,%s,%s,Daiji,,0,0,0,,{\\an5\\pos(%d,%d)\\fs%d}%s"
                            % (ass_time(d0), ass_time(d1), w // 2,
                               oy0 - int(f2 * 0.62), f2, u"".join(l2)))

    irowake_ctx = irowake_junbi(mi, [tx for (_s, _e, tx) in honbun])
    for (st, en, tx) in honbun:
        hook = st < hook_until - 0.01
        base_size = int(size * 1.35) if hook else hitotsu
        room = w - side * 2 - base_size * 0.25
        lines, fs = fit_to_box(tx, room, base_size,
                               3 if hook else max_lines, tsubushi)
        # 色分けは折り返しのあと（折り返しの位置と文字の大きさは変わらない）
        lines = irowake(lines, irowake_ctx, tx)
        pre = u"{\\fs%d}" % fs if fs != hitotsu else u""
        body.append(u"Dialogue: 0,%s,%s,%s,,0,0,0,,%s%s"
                    % (ass_time(st), ass_time(en),
                       u"Hook" if hook else u"Def", pre, u"\\N".join(lines)))

    io.open(path, "w", encoding="utf-8", newline="\n").write(
        u"\n".join(head + body) + u"\n")
    return len([b for b in body if b.startswith(u"Dialogue: 0")])


# ■ 絵として使ってはいけないフォルダ（2026-10-13・本人の採点から）
#
# 本人の採点で「ひどい」21件のうち9件が、**たった1枚の同じ絵**だった。
#
#   一覧/9-99_無職転生Ⅱ 特番_01.png  … 9回
#   → カタログに説明がありません / 話数ちがい
#
# これは絵ではなく、**番号をふった一覧シート**（画像一覧_01.png の類）。
# 画像フォルダの中に「一覧」フォルダが 327枚 あり、それが候補に
# 入っていた。どの #指定 にも当たらないので、**既定の絵として
# 何度も選ばれていた。** 絵ではないものを動画に出してはいけない。
# ■ 一覧は **置き場所.py に1回だけ**（2026-10-27）
#
# ここにしか無かったので miru.py が外しておらず、327枚の一覧シートを
# 説明づけしていた。道と同じく共通の置き場から取る。
# 古い 置き場所.py でも動くよう、無ければ今までの字面に落ちる。
try:
    TSUKAWANAI_FOL = tuple(置き場所.tsukawanai_fol())
except Exception:
    TSUKAWANAI_FOL = (u"一覧", u"確認用", u"素材", u"_選んだ画像", u"候補")

# 髪の色の言葉。カタログの「2人目を書いたか」を数えるのに使う。
# miru.py の JP_HAIR と同じものを 置き場所.py に置いてある
# （食いちがうと「2色目を書いたのに1色しか数えない」が黙って通る）。
try:
    KAMI_IRO = tuple(置き場所.kami_iro())
except Exception:
    KAMI_IRO = (u"青髪", u"赤髪", u"緑髪", u"金髪", u"茶髪",
                u"白髪", u"黒髪", u"紫髪", u"桃色の髪", u"橙の髪")


def _walk_images(root):
    """話数フォルダなど、下の階層もたどって画像を集める。

    一覧シートなど「絵ではないもの」のフォルダは、はじめから入れない。
    """
    out = []
    for cur, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in TSUKAWANAI_FOL]
        dirs.sort(key=natkey)
        rel = os.path.relpath(cur, root)
        rel = u"" if rel == "." else rel.replace(os.sep, u"/")
        atama = rel.split(u"/")[0] if rel else u""
        if atama in TSUKAWANAI_FOL:
            continue
        for n in sorted([x for x in files if x.lower().endswith(EXTS)], key=natkey):
            out.append(((rel + u"/" + n) if rel else n, os.path.join(cur, n)))
    return out


def list_images(d, extra=None, kakusu=False):
    """画像フォルダ(話数フォルダを含む)と図表フォルダを見る。

    名前は「無職転生 第11話/0012.jpg」のようにフォルダ名つきで扱う。
    重ならなければ、ファイル名だけでも指定できる。
    """
    if not os.path.isdir(d):
        die(u"画像フォルダが見つかりません: " + d)
    found = _walk_images(d)
    if not found:
        die(u"画像フォルダに画像がありません: " + d)
    names = [k for (k, _v) in found]
    where = dict(found)

    base = {}
    for (k, _v) in found:
        base.setdefault(k.split(u"/")[-1], []).append(k)
    for (bn, ks) in base.items():
        if len(ks) == 1 and bn not in where:
            where[bn] = where[ks[0]]

    subs = sorted(set(k.rsplit(u"/", 1)[0] for k in names if u"/" in k), key=natkey)
    if subs and kakusu:
        # おすすめ紹介の回は、この回で使う作品だけをあとで並べる（osusume_matome）
        say(u"画像 %d枚 (%d フォルダ) を数えました" % (len(names), len(subs)))
    elif subs:
        say(u"画像 %d枚 (%d フォルダ)" % (len(names), len(subs)))
        for sb in subs:
            say(u"    %-30s %d枚" % (sb, sum(1 for k in names if k.startswith(sb + u"/"))))
        loose = sum(1 for k in names if u"/" not in k)
        if loose:
            say(u"    %-30s %d枚" % (u"(直下)", loose))

    figs = []
    if extra and os.path.isdir(extra):
        figs = sorted([n for n in os.listdir(extra) if n.lower().endswith(EXTS)], key=natkey)
        for n in figs:
            where[n] = os.path.join(extra, n)
        if figs:
            say(u"図表を %d枚 読み込みました (%s)" % (len(figs), extra))
    return names + figs, where


# ---------------------------------------------------------------- 割り当て
def jissoku_hikidashi():
    u"""「、」の切れはしごとに測った長さを、本文で引ける形にして返す。

    ■ 「前から順に使い切る」ではいけない（2026-10-07）

    はじめは pop() で使い切る形にしていた。ところが refine_cues は
    **同じ本文に対して2回** split_text_by_time を呼ぶ:

        ① 文に割るとき（この段落は文が1つなので、何も割らない）
        ② その文を「、」で割るとき ← ここが本番

    ①で中身をぜんぶ使い切ってしまい、**②には何も残っていなかった。**
    そのため「、」の切れ目は結局ぜんぶ文字数で割られ、
    測った長さを入れても数字が1つも動かなかった（4回くり返した）。

    いまは使い切らない。同じ本文が何度も出てくるときは、
    **値がそろっているときだけ**使う。ばらついていれば使わない
    （どれが今の1つか決められないので、当てずっぽうより危ない）。
    """
    hk = dict()
    for (ko, by, k3) in JISSOKU_KOMA:
        hk.setdefault(ko, []).append((by, k3))
    return hk


def jissoku_hitotsu(hk, ko):
    u"""その切れはしの「測った長さ」。決められないときは None。"""
    # ■ 同じ本文が2回以上出てきたら、使わない（2026-10-07）
    #
    # 「近ければ平均してよい」にしたら、いちばん大きいずれが
    # 0.96秒 → 1.81秒 と**悪くなった。**
    # どの1つを指しているか決められないものを使うと、
    # 当てずっぽうより大きく外す。1回しか出てこない本文だけ使う。
    v = hk.get(ko)
    if not v or len(v) != 1:
        return None
    return v[0][0]


def jissoku_iki(hk, ko):
    u"""その切れはしのあとで、本当に声が止まったか。分からなければ None。"""
    v = hk.get(ko)
    if not v or len(v) != 1:
        return None
    return v[0][1]


def kire_me_erabu(hk, piece, max_chars):
    u"""「、」の切れはしのうち、**声が止まった所でだけ**切るようにまとめ直す。

    ■ 声が止まっていない所で切ると、合わせようが無い（2026-10-07）

    残っていたずれを数えたら、0.3秒を超えた 45件は 206件中の22%。
    材料で「息継ぎしない「、」」にした割合 27% とほぼ同じだった。

    **つまり残りは全部「声が止まっていない所で字幕を切った」ぶん。**
    そこには合わせ先の「間」が無いので、文字数で割るしかなく、
    読む速さのばらつき(±25%)がそのままずれになる。
    いくら測り方を良くしても、ここは原理的に詰められない。

    切らなければ、ずれない。声が止まった所でだけ切る。
    ただし字幕が長くなりすぎるときは、読めなくなるので切る。
    """
    if not hk:
        return piece
    out, cur = [], u""
    for i, x in enumerate(piece):
        cur += x
        iki = jissoku_iki(hk, x)
        owari = (i == len(piece) - 1)
        # 声が止まった／分からない／長すぎる／最後 なら、ここで切る
        if owari or iki is None or iki or disp_len(cur) >= max_chars:
            out.append(cur)
            cur = u""
    if cur:
        if out:
            out[-1] += cur
        else:
            out.append(cur)
    return out


def jissoku_nagasa(hk, text):
    u"""その本文ぜんぶの「測った長さ」。1つでも欠けていれば None。"""
    if not hk:
        return None
    kei = 0.0
    for ko in kugiri(text, 0):
        b2 = jissoku_hitotsu(hk, ko)
        if b2 is None:
            return None
        kei += b2
    return kei if kei > 0 else None


def split_text_by_time(text, st, en, pieces, hk=None):
    """text を pieces(文などの断片)に分け、時間を割り振る。

    ■ ここが「測った長さ」を捨てていた大元（2026-10-07）

    1行ずつの音声で測った長さを、はじめは split_by_kuten にだけ入れていた。
    ところが**字幕はその前に refine_cues でもう割られていて**、
    そこがこの関数（文字数の比）を使っていた。
    後ろでいくら直しても、**切れ目はすでに決まっていた。**
    だから「測った長さを入れたのに数字が1つも動かない」が3回続いた。

    いま、測った長さがあればそれで割る。無い所だけ文字数で割る。
    """
    span = en - st
    naga = None
    if hk and len(pieces) > 1:
        n2 = [jissoku_nagasa(hk, x) for x in pieces]
        if all(x is not None for x in n2) and sum(n2) > 0:
            kei2 = float(sum(n2))
            naga = [span * (x / kei2) for x in n2]
    if naga is None:
        total_chars = float(sum(len(x) for x in pieces)) or 1.0
        naga = [span * (len(x) / total_chars) for x in pieces]
    out, t = [], st
    for i, piece in enumerate(pieces):
        e = en if i == len(pieces) - 1 else t + naga[i]
        out.append((t, e, piece))
        t = e
    return out


SENT_END = re.compile(u"(?<=[。！？])")


def detect_silences(path, noise_db, min_len):
    """merged.wav の中の無音区間を拾う。返り値は (開始, 終了) の並び。"""
    r = subprocess.run(
        [need("ffmpeg"), "-hide_banner", "-nostats", "-i", path,
         "-af", "silencedetect=noise=%ddB:d=%.2f" % (noise_db, min_len),
         "-f", "null", "-"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    log = r.stdout.decode("utf-8", "replace")
    outs, st = [], None
    for m in re.finditer(r"silence_(start|end):\s*(-?[0-9.]+)", log):
        if m.group(1) == "start":
            st = float(m.group(2))
        elif st is not None:
            outs.append((st, float(m.group(2))))
            st = None
    return outs


def _snap_pass(bounds, centers, tol, lengths, total):
    """各切れ目をいちばん近い「間」に合わせる。合わせられなかった所は
    前後の合った所から、文字数の比で埋め直す。"""
    n = len(bounds)
    anchor = [None] * n
    prev = -1e9
    for i in range(n):
        cand = [c for c in centers if abs(c - bounds[i]) <= tol and c > prev + 0.30]
        if cand:
            best = min(cand, key=lambda c: abs(c - bounds[i]))
            anchor[i] = best
            prev = best
    # 合わなかった区間を、両隣の確定値のあいだに文字数比で配る
    out = list(bounds)
    i = 0
    while i < n:
        if anchor[i] is not None:
            out[i] = anchor[i]
            i += 1
            continue
        j = i
        while j < n and anchor[j] is None:
            j += 1
        lo = out[i - 1] if i > 0 else 0.0
        hi = anchor[j] if j < n else (total if total > lo else None)
        if hi is None:
            i = j
            continue
        seg = lengths[i:j + 1]
        tot = float(sum(seg)) or 1.0
        acc = 0.0
        for k in range(i, j):
            acc += lengths[k]
            out[k] = lo + (hi - lo) * (acc / tot)
        i = j
    # 単調性を保つ
    for i in range(1, n):
        if out[i] <= out[i - 1]:
            out[i] = out[i - 1] + 0.30
    return out, sum(1 for x in anchor if x is not None)


def speech_runs(sils, total, pad):
    """無音の裏返し = 実際に声が出ている区間。"""
    runs, t = [], 0.0
    for (a, b) in sils:
        if a - t > 0.12:
            runs.append((t, a))
        t = b
    if total - t > 0.12:
        runs.append((t, total))
    return runs


def split_sentences(text):
    return [x.strip() for x in SENT_END.split(u" ".join(text.split())) if x.strip()]


def _speech_map(runs):
    """実時間 <-> 発話だけの時間 を行き来するための表。"""
    spans, acc = [], 0.0
    for (a, b) in runs:
        spans.append((a, b, acc))
        acc += (b - a)
    return spans, acc


def _to_real(spans, x):
    """発話時間 x 秒の地点が、実時間でどこか。"""
    for (a, b, base) in spans:
        if x <= base + (b - a) + 1e-9:
            return a + max(0.0, x - base)
    return spans[-1][1] if spans else 0.0


SPEN = float(os.environ.get("MS_SPEN", "1.2"))   # 文をまとめる時の罰
RPEN = float(os.environ.get("MS_RPEN", "0.08"))  # 区間をまとめる時の罰
FPEN = float(os.environ.get("MS_FPEN", "1.0"))   # 区切り数が合わない時の罰


def align_runs_to_sentences(runs, weights, frags=None, max_s=6, max_r=14):
    """文の並びと発話区間の並びを、群どうしで対応づける(動的計画法)。

    「文k個 ↔ 発話区間r個」をひとつの組として、
        |その組の発話時間 - 文字数から予想される長さ|
    の合計が最小になる分け方を選ぶ。長さで合わせるので、
    途中で読む速さが変わっても誤差が累積しない。

    ・文の中に「間」がある(読点など) → 1文に複数の区間
    ・文の間に「間」がない           → 複数の文で1区間
    どちらも同じ枠組みで扱える。返り値は (文の開始index, 区間の範囲) の並び。
    """
    m, n = len(runs), len(weights)
    if m == 0 or n == 0:
        return None
    dur = [b - a for (a, b) in runs]
    ps = [0.0]
    for d in dur:
        ps.append(ps[-1] + d)
    W = [0.0]
    for w in weights:
        W.append(W[-1] + w)
    rate = (ps[-1] or 1.0) / (W[-1] or 1.0)

    band = max(25, int(m * 0.18))
    lo = [0] * (n + 1)
    hi = [m] * (n + 1)
    for j in range(n + 1):
        c = int(round(m * (W[j] / (W[-1] or 1.0))))
        lo[j] = max(0, c - band)
        hi[j] = min(m, c + band)
    lo[0] = hi[0] = 0
    lo[n] = hi[n] = m

    INF = float("inf")
    dp = [dict() for _ in range(n + 1)]
    bk = [dict() for _ in range(n + 1)]
    dp[0][0] = 0.0
    for j in range(1, n + 1):
        js = range(max(0, j - max_s), j)
        for i in range(lo[j], hi[j] + 1):
            best, barg = INF, None
            for jp in js:
                prev = dp[jp]
                if not prev:
                    continue
                want = rate * (W[j] - W[jp])
                pen = SPEN * (j - jp - 1)
                fwant = sum(frags[jp:j]) if frags else None
                ip_lo = max(lo[jp], i - max_r)
                for ip in range(ip_lo, i + 1):
                    pv = prev.get(ip)
                    if pv is None:
                        continue
                    c = pv + abs((ps[i] - ps[ip]) - want) + pen + RPEN * (i - ip - 1)
                    if fwant is not None:
                        c += FPEN * abs((i - ip) - fwant)
                    if c < best:
                        best, barg = c, (jp, ip)
            if barg is not None:
                dp[j][i] = best
                bk[j][i] = barg
    if m not in dp[n]:
        return None
    groups, j, i = [], n, m
    while j > 0:
        jp, ip = bk[j][i]
        groups.append((jp, j, ip, i))
        j, i = jp, ip
    groups.reverse()
    return groups


def times_from_groups(runs, groups, weights, total):
    """群ごとの時間を、文ごとの (開始, 終了) に配る。"""
    n = len(weights)
    st = [0.0] * n
    en = [0.0] * n
    for (j0, j1, i0, i1) in groups:
        if i1 <= i0:                       # 区間が割り当たらなかった群
            a0 = runs[i0][0] if i0 < len(runs) else total
            b0 = a0
        else:
            a0, b0 = runs[i0][0], runs[i1 - 1][1]
        w = [weights[t] for t in range(j0, j1)]
        tw = float(sum(w)) or 1.0
        acc = 0.0
        for idx, t in enumerate(range(j0, j1)):
            st[t] = a0 + (b0 - a0) * (acc / tw)
            acc += w[idx]
            en[t] = a0 + (b0 - a0) * (acc / tw)
    out = []
    for t in range(n):
        s2 = max(0.0, st[t] - LEAD)
        if out and s2 < out[-1][0] + 0.30:
            s2 = out[-1][0] + 0.30
        out.append([s2, en[t]])
    for t in range(n - 1):
        out[t][1] = max(out[t][0] + 0.30, out[t + 1][0])
    out[n - 1][1] = max(out[n - 1][0] + 0.30, total)
    return out


PAUSE_CHARS = u"、,，"


def _frags(sent):
    """VOICEPEAK が区切って読む数 = 読点の数 + 1。"""
    return 1 + sum(1 for c in sent if c in PAUSE_CHARS)


def _runs_from(sils, total, min_len):
    """無音のうち min_len 以上のものだけを切れ目とみなす。"""
    keep = [(a, b) for (a, b) in sils if (b - a) >= min_len]
    runs, t = [], 0.0
    for (a, b) in keep:
        if a - t > 0.12:
            runs.append((t, a))
        t = b
    if total - t > 0.12:
        runs.append((t, total))
    return runs


def choose_granularity(sils, total, n_sent, n_frag):
    """無音のしきい値を変えながら、台本の構造に一番合う粒度を選ぶ。

    文の数か、読点で区切った数と一致すれば、推測なしで対応が取れる。
    """
    best = None
    for L in (0.06, 0.09, 0.12, 0.15, 0.18, 0.22, 0.26, 0.30, 0.36, 0.45, 0.60, 0.80):
        runs = _runs_from(sils, total, L)
        m = len(runs)
        if m < 2:
            continue
        ds, df = abs(m - n_sent), abs(m - n_frag)
        kind = "sent" if ds <= df else "frag"
        score = min(ds, df)
        key = (score, 0 if score == 0 else 1, abs(L - 0.25))
        if best is None or key < best[0]:
            best = (key, L, runs, kind, score)
    if best is None:
        return None, None, None, None
    return best[1], best[2], best[3], best[4]


def find_part_audio(folder, audio_name):
    """1行ずつの音声ファイルを探す。あれば推測は一切要らなくなる。"""
    base = os.path.basename(audio_name).lower()
    cands = []
    for d in (os.path.join(folder, "output"), os.path.join(folder, "outputs"),
              os.path.join(folder, "wav"), os.path.join(folder, u"音声"),
              os.path.join(folder, u"音声出力"), os.path.join(folder, "voice"),
              os.path.join(folder, "out"), os.path.join(folder, "parts"),
              folder):
        if not os.path.isdir(d):
            continue
        ns = [n for n in os.listdir(d)
              if n.lower().endswith((".wav", ".mp3", ".flac")) and n.lower() != base]
        if len(ns) >= 3:
            ns.sort(key=natkey)
            cands.append((d, ns))
    if not cands:
        return None, []
    cands.sort(key=lambda x: -len(x[1]))
    return cands[0]


def srt_texts(path):
    """subtitle.srt から本文だけを順に取り出す(時刻は使わない)。"""
    raw = io.open(path, encoding="utf-8-sig", errors="replace").read().replace("\r\n", "\n")
    out = []
    for b in re.split(r"\n\s*\n", raw):
        lines = [x for x in b.strip().split("\n") if x.strip()]
        if len(lines) < 3:
            continue
        body = u" ".join(lines[2:]).strip().lstrip(u"\ufeff")
        if body:
            out.append(body)
    return out


def _norm(t):
    return u"".join(t.split())


# 突き合わせるときに無視する字（句読点・かっこ・空白）
KUTOU_MUSHI = u"、。，．,.！？!?・…「」『』（）() 　"


def _norm_k(t):
    u"""句読点も落とした形。**台本と subtitle.srt を突き合わせるときだけ**使う。"""
    return u"".join(ch for ch in u"".join(t.split()) if ch not in KUTOU_MUSHI)


def group_sentences(sents, chunks):
    """台本の文を、音声のかたまり(SRTの各キュー)に振り分ける。

    ■ 句読点は見ない（2026-11-11・本人のログ：ラブコメ20選）

        台本  … 続く作品は、とらドラ！、制作はJ.C.スタッフ。
        音声側… 続く作品は、とらドラ！制作はJ.C.スタッフ。

    subtitle.srt を作る側が「！」のあとの「、」を落とす。前は1文字でも違うと
    「subtitle.srt の本文が台本と一致しません」で**測る道をまるごと降りて**、
    1行ずつの音声の長さを足して一律 0.9882倍する道（段落の境目も測らない・
    文は文字数で割る）に落ちていた。本人の画面で いちばん大きいずれ 1.36秒・
    「0枚は1行ずつの音声で測った長さで割りました」。

    無職転生の台本には「！、」が無いので当たらなかった。20選は
    「とらドラ！、制作は…」と題名のすぐあとに「、」が来るので、**必ず当たる。**
    ここで知りたいのは「どの文がどの音声か」で、言葉が同じなら決まる。
    """
    groups, i = [], 0
    for ch in chunks:
        target = _norm_k(ch)
        acc, took = u"", []
        while i < len(sents):
            nxt = acc + _norm_k(sents[i])
            if not target.startswith(nxt):
                break
            acc = nxt
            took.append(i)
            i += 1
            if acc == target:
                break
        if not took:
            return None
        groups.append(took)
    if i != len(sents):
        return None
    return groups


def align_boundaries(expected, cands):
    """期待位置の並びを、候補(実際の間)の並びに順番を保って割り当てる。"""
    n, m = len(expected), len(cands)
    if n == 0 or m < n:
        return None, 0
    INF = float("inf")
    prev = [abs(cands[i] - expected[0]) for i in range(m)]
    back = [[0] * m for _ in range(n)]
    for j in range(1, n):
        cur = [INF] * m
        best_v, best_i = INF, 0
        for i in range(m):
            if i >= 1 and prev[i - 1] < best_v:
                best_v, best_i = prev[i - 1], i - 1
            if i >= j and best_v < INF:
                cur[i] = best_v + abs(cands[i] - expected[j])
                back[j][i] = best_i
        prev = cur
    last = min(range(m), key=lambda i: prev[i])
    out = [0.0] * n
    i = last
    for j in range(n - 1, -1, -1):
        out[j] = cands[i]
        i = back[j][i]
    return out, n


def card_basho(rows, chaps):
    u"""章タイトルのカードを、どの行の前に入れるかを求める。

    差し替えの番号合わせと、実際にカードを入れるところの
    **2か所で同じ答えを使う**ために、関数にしてある。
    （別々に数えていたせいで番号が1つずれていた）
    """
    out, tsukatta = [], set()
    hon = [r[2] for r in rows]
    for (key, title, _eps) in (chaps or []):
        for i in range(len(rows)):
            if i in tsukatta or key not in rows[i][2]:
                continue
            tsukatta.add(i)
            if i == 0:
                break          # いちばん最初はカードを入れない
            if (title or u"").strip() == MUDAI:
                break          # 右上に何も出さない章（はじめに）はカードも入れない
            if DAIJI[0] and wa_sakuhin_shou(title):
                # 作品の章は、声の無い1.5秒のカードをはさまない。
                # 題名と制作を言う1文そのものを「題字の画面」にする（daiji_basho）。
                break
            out.append((shou_atama(hon, i, title), title))
            break
    out.sort()
    return out


def daiji_basho(rows, chaps):
    u"""作品の頭の1文（題名と制作を言う文）が、どの行からどの行までか。

    本人の指定（2026-11-15）:
      ③「最初の作品は」等の作品が切り替わるシーンは、エフェクトで切り替える
      ④ タイトルと制作会社を説明するところの字幕は、添付のような配置

    返すのは (頭の行, 終わりの行, 章の名前, 作品名, 制作) の並び。
    文は「最初にご紹介する作品は、ニセコイ、制作はシャフト。」の形（104節）。
    「とらドラ！、制作は…」は「！」で文が切れるので、**「制作は」のある行まで**を1文と見る。
    """
    out, tsukatta = [], set()
    hon = [r[2] for r in rows]
    for (key, title, _eps) in (chaps or []):
        if not wa_sakuhin_shou(title):
            continue
        for i in range(len(rows)):
            if i in tsukatta or key not in hon[i]:
                continue
            tsukatta.add(i)
            s0 = bun_atama(hon, i)
            e0 = i
            for j in range(i, min(len(rows), i + 5)):
                if u"制作は" in hon[j]:
                    e0 = j
                    break
            while e0 + 1 < len(rows) and e0 - i < 6 \
                    and not hon[e0].rstrip().endswith((u"。", u"！", u"？")):
                e0 += 1
            bun = u"".join(x.strip() for x in hon[s0:e0 + 1])
            m = re.search(u"(?:作品は|続いては)、?(.+?)、?制作は(.+?)。?$", bun)
            if m:
                sakuhin, seisaku = m.group(1).strip(u"、 "), m.group(2).strip(u"。 ")
            else:
                sakuhin = u"".join(x for x in title.split(u"\\N")[:-1]) or title
                seisaku = u""
            out.append((s0, e0, title, sakuhin, seisaku))
            break
    return out


def toshi_bangou(rows, kaado):
    u"""本人が見ている通し番号 → 割り当て表の行。

    ■ なぜ要るか（本人の27件の指定が、18番から1つずつずれていた）

    本人が番号を読むのは 確認用/一覧.txt と 確認用/コマ一覧_01.png。
    そこには**章タイトルのカードも1コマとして入っている**（278コマ）。
    ところが差し替えは、カードを入れる前の割り当て表（267行）に
    当てていた。カードが1枚はさまるたびに、そこから先が1つずつずれる。

    本人が18番を空けていたので気づけた（18番＝「ヒトガミの目的」のカード）。

    返り値: {通し番号: 行(0から)}, {通し番号: 章の名前}（カードのぶん）
    """
    basho = dict(kaado or [])
    ban, card_ban, d = {}, {}, 0
    for i in range(len(rows)):
        if i in basho:
            d += 1
            card_ban[d] = basho[i]
        d += 1
        ban[d] = i
    return ban, card_ban


def jikan_awase(a0, b0, moji, cands, omomi=0.6):
    u"""かたまりの切れ目を「間」に割り当てる。**尺の見合いで選ぶ。**

    moji  … かたまりごとの文字数
    cands … (時刻, 間の長さ) の並び（時刻順）

    ■ なぜ「位置」ではなく「尺」で見るのか

    前は「文字数で割った位置に、いちばん近い間」を選んでいた。
    ところが読む速さは かたまりごとに ±25% ばらつくので、見積もりの位置
    そのものが 0.5秒ずれる。そこから近いものを選ぶと、**一度ずれると
    その先も引きずる。**

    尺で見れば、ずれは持ち越さない。
    「このかたまりは12文字だから、だいたい 1.9秒 のはず」を
    1つずつ確かめながら進む。

    費用 = Σ |実際の尺 − 文字数ぶんの尺| ÷ 文字数ぶんの尺   （割合で見る）
           − 重み × Σ 間の長さ（0.4秒で頭打ち）

    割合で見るのは、短いかたまりの 0.2秒 と
    長いかたまりの 0.2秒 を同じ重さにしないため。
    """
    k = len(moji)
    m = len(cands)
    if k < 2 or m < k - 1:
        return None
    hayasa = (b0 - a0) / float(max(1, sum(moji)))      # 1文字あたりの秒
    mezasu = [max(0.12, moji[j] * hayasa) for j in range(k)]
    INF = float("inf")

    def hiyou(d, j, L):
        return abs(d - mezasu[j]) / mezasu[j] - omomi * min(L, 0.4)

    # dp[j][i] … j+1番目までの切れ目を決め、最後が cands[i] のときの最小費用
    dp = [[INF] * m for _ in range(k - 1)]
    back = [[-1] * m for _ in range(k - 1)]
    for i in range(m):
        t, L = cands[i]
        if t <= a0:
            continue
        dp[0][i] = hiyou(t - a0, 0, L)
    for j in range(1, k - 1):
        for i in range(m):
            t, L = cands[i]
            best, bi = INF, -1
            for q in range(i):
                if dp[j - 1][q] >= INF:
                    continue
                d = t - cands[q][0]
                if d <= 0.05:
                    continue
                v = dp[j - 1][q] + hiyou(d, j, L)
                if v < best:
                    best, bi = v, q
            dp[j][i] = best
            back[j][i] = bi
    best, bi = INF, -1
    for i in range(m):
        if dp[k - 2][i] >= INF:
            continue
        d = b0 - cands[i][0]
        if d <= 0.05:
            continue
        v = dp[k - 2][i] + abs(d - mezasu[k - 1]) / mezasu[k - 1]
        if v < best:
            best, bi = v, i
    if bi < 0:
        return None
    out, j = [0.0] * (k - 1), k - 2
    i = bi
    while j >= 0 and i >= 0:
        out[j] = cands[i][0]
        i = back[j][i]
        j -= 1
    return out


# ■ 数字はぜんぶ実測で決めた（2026-10-06・乱数6〜8通り × 区切り330枚）
#
#   直す前                        最大 8.66秒 / 平均 0.37 / 0.3秒超 7%
#   place_in_chunk を直して       最大 1.88秒 / 平均 0.16 / 0.3秒超 2%
#   「、」の切れ目に罰を入れて     最大 1.68秒 / 平均 0.16 / 0.3秒超 2%
#   文の tol を 2.4 にして        最大 1.57秒 / 平均 0.16 / 0.3秒超 2%
#
# ここまでの数字は、**測り方を直してから**出したもの。
# それまでの測り方は、同じ本文のかたまりを取りちがえて
# 7秒といった偽のずれを出していた（かたまりに背番号を付けて直した）。
NAGASA_OMOMI = [15.0]      # 間の長さをどれだけ重く見るか
TEN_NAGASA = [0.22]        # 「、」の息継ぎの長さの目安
TEN_BATSU = [20.0]         # それより長い間に付く罰（実測で決めた）
# 錨を「段落の境目だけ」にするか。**実測で False にした**（2026-10-06）。
#
#   錨=全部（文の切れ目も固定）… 最大 1.68 / 0.3秒超 2%
#   錨=段落だけ（文も動かす）  … 最大 1.61 / 0.3秒超 8%
#
# place_in_chunk を直したあとは、その答えは十分よい。
# 固定したほうが、そのあとの「、」の割り直しが安定する。
# （直す前は、ここが外れると誰も直せず、段落まるごとずれていた）
IKARI_DANRAKU = [False]


# 寄せ先を1つも採らないときの費用（秒あつかい）。
#
# ■ なぜ「採らない」を許すのか（2026-10-10）
#
# 前は「候補が足りなければ丸ごとあきらめる」(m < n で None)、
# 足りていれば「全部の切れ目に必ず1つずつ割り当てる」だった。
# **ろくな寄せ先が無い切れ目にも、無理に割り当てていた。**
# 1つずつ断れるようにすると、無理な割り当てが消え、
# 候補が足りないだけで全部あきらめることも無くなる。
MIYOSE_BATSU = [0.30]

# 遠くへ寄せてよいのは、**はっきりした「間」のときだけ**。
#
# ■ 不合格の1件を、その場で見て決めた（2026-10-10）
#
# 実測ありの乱数3で 1.54秒。その区間だけ印を付けて出した。
#
#   a0=488.33 b0=499.93 測った=False tol=1.60
#   exp   = [491.99, 497.94]       ← 文字数の見当。本当は 491.23
#   候補  = [(492.77, 0.14)]       ← **0.14秒しかない途切れ、1つだけ**
#   決まり = [492.77, 498.14]
#
# 見当は 0.76秒ずれていた。そこへ 0.78秒 先の **0.14秒の途切れ**に
# 寄せたので、**0.76秒 → 1.54秒 と悪くなった。**
# 0.14秒は息継ぎではなく、子音の切れめかもしれない長さ。
# それを根拠に 0.78秒も動かしてはいけない。
#
# 窓を一律に絞ると直るが、それは測って悪かった（枚数が3倍）。
# 遠くの「間」でも、**長ければ**寄せたほうが良いからだ。
#
# 長さで分けるのも、一律にかけると悪かった。
#
#   長さで窓を分ける（はっきり=0.20秒）… 0.45秒超 8% / 7% / 4%
#   かけない                            …            2% / 2% / 2%
#
# **本物の「、」の息継ぎは 0.10〜0.20秒 にもあるので、
#   長さだけで切ると、効いていた寄せまで落ちる。**
#
# 上の1件を分けているのは長さではなく、**候補の少なさ**だった。
# 11.6秒の区間に切れ目が2つあって、候補が 1つしか無い。
# 候補が足りていないときの対応づけは**決まりようがない**ので、
# 遠くへ跳ぶ根拠にならない。候補が足りているなら、
# 順番を保った対応づけがちゃんと効くので、遠い寄せも信じてよい。
#
# なので「候補が切れ目より少ないときだけ、短い間への遠い寄せを断る」。
CHIKAKU = [0.35]          # ここまでは、どんな間へでも寄せてよい
HAKKIRI = [0.20]          # これ以上の間を「はっきりした間」とみなす


def nagasa_awase(exp, cands, omomi=None, kuten=None, tol=None):
    u"""切れ目を「間」に割り当てる。距離だけでなく**間の長さ**も見る。

    cands は (時刻, 間の長さ) の並び。順番は保つ。

    ■ なぜ長さを見るのか

    本物の声は、子音や息つぎで**言葉の途中でも 0.02〜0.09秒 切れる。**
    距離だけで選ぶと、近いというだけでその途切れに吸い寄せられ、
    かえって悪くなる（実測で 0.3秒超が 27%）。
    「、」のあとの息継ぎは、それより長い。**長い間ほど切れ目らしい。**

    費用 = 距離 − 重み × 間の長さ（長さは 0.5秒で頭打ち）
    """
    n, m = len(exp), len(cands)
    if n == 0:
        return None
    INF = float("inf")

    om = NAGASA_OMOMI[0] if omomi is None else omomi
    # ■ 硬い窓。これより遠い寄せは、DPの中で**考えない**（2026-10-10）
    #
    # ここが「まちがった間に寄る」の正体だった。費用は
    #
    #     距離 − 15.0 × 間の長さ （＋長すぎる間への罰）
    #
    # で、長さの項が距離の項より一桁大きい。数えるとこうなる。
    #
    #   「、」の切れ目 … 0.05秒の間から 0.22秒の間へ乗りかえる値打ち 2.55
    #   「。」の切れ目 … 0.05秒の間から 0.50秒の間へ        値打ち 6.75
    #
    # **費用は秒だてなので、DPは切れ目を 2.55秒・6.75秒 動かしてでも
    #   長い間に乗せる。** 本物の間なので「声の中で切り替わる」検査には
    #   引っかからないが、字幕は何秒もずれる。
    #
    # tol は**後から弾く**だけだった。弾いた切れ目は文字数に戻せても、
    # **その隣は、歪んだDPが置いた所に残る。**
    # 窓をDPの中に入れれば、歪んだ並びそのものが選ばれなくなる。
    mado = float(tol) if tol else INF

    # ■ 「。」の切れ目と「、」の切れ目を、同じ目で見てはいけない（2026-10-06）
    #
    # 「。」のあとの間は長く、「、」の息継ぎは短い（実測 0.1〜0.35秒）。
    # なのに「長い間ほど切れ目らしい」を**どの切れ目にも同じようにかけていた**ので、
    # 「、」の切れ目が、となりの「。」の長い間に吸い寄せられた。
    # そこが錨として固定されると、その段落がまるごとずれる。
    #
    # kuten[j] が True なら「。」の切れ目。長い間を好む。
    # False なら「、」の切れ目。長すぎる間はむしろ避ける。
    ten_ue = TEN_NAGASA[0]       # 「、」の息継ぎの上限の目安
    ten_batsu = TEN_BATSU[0]     # それより長い間に付く罰

    # 候補が切れ目より少ない＝対応づけが決まりようがない区間
    tarinai = (m < n)

    def hiyou(j, i):
        t, L = cands[i]
        d = abs(t - exp[j])
        # 候補が足りない区間でだけ、短い間への遠い寄せを断る
        mado_koko = mado
        if tarinai and L < HAKKIRI[0]:
            mado_koko = min(mado, CHIKAKU[0])
        if d > mado_koko:
            return INF
        if kuten and j < len(kuten) and not kuten[j]:
            # 「、」の切れ目。長すぎる間は、となりの「。」の間かもしれない
            return d - om * min(L, ten_ue) + ten_batsu * max(0.0, L - ten_ue)
        # 「。」の切れ目。長い間ほど切れ目らしい。
        # （「短すぎる間に罰を付ける」も試したが、実測で何も変わらなかった。
        #   下限 0.4 にすると かえって悪化したので、入れていない）
        return d - om * min(L, 0.5)

    # best[j][i] … 切れ目を j 個決めて、候補を i 個まで使ったときの最小費用。
    # 進み方は2つだけ。
    #   ① 切れ目 j は候補 k(>= i) に寄せる  … 費用 hiyou(j, k)
    #   ② 切れ目 j は寄せない               … 費用 MIYOSE_BATSU（候補は使わない）
    # 順番は i が戻らないことで保たれる。
    batsu = MIYOSE_BATSU[0]
    best = [[INF] * (m + 1) for _ in range(n + 1)]
    kara = [[None] * (m + 1) for _ in range(n + 1)]
    best[0][0] = 0.0
    for j in range(n):
        for i in range(m + 1):
            v = best[j][i]
            if v == INF:
                continue
            # ② 寄せない
            if v + batsu < best[j + 1][i]:
                best[j + 1][i] = v + batsu
                kara[j + 1][i] = (i, None)
            # ① どれかに寄せる
            for k in range(i, m):
                h = hiyou(j, k)
                if h == INF:
                    continue
                if v + h < best[j + 1][k + 1]:
                    best[j + 1][k + 1] = v + h
                    kara[j + 1][k + 1] = (i, k)
    i = min(range(m + 1), key=lambda x: best[n][x])
    if best[n][i] == INF:
        return None
    # **寄せなかった切れ目は None を返す。** 呼ぶほうが、
    # 寄せた所から割り直す（文字数のまま取り残さない）。
    out = [None] * n
    for j in range(n, 0, -1):
        pi, k = kara[j][i]
        if k is not None:
            out[j - 1] = cands[k][0]
        i = pi
    return out


NOISE_DB = [-35]           # 無音と見なす音量（本体の --noise-db に合わせる）

# 1行ずつの音声で実測する仕組みを使うか。検査から False にして、
# **使えなかったときの道（文字数で割る）も必ず測る。**
#
# 本物の読み上げが「、」で必ず息を継ぐとはかぎらない。
# 数が合わなければ文字数で割る道に落ちるので、そちらも検査しないと、
# 本人の画面でだけずれる、がまた起きる。
JISSOKU_TSUKAU = [True]


def kugiri_moji(tx):
    u"""その文が「、」「。」でいくつの切れはしに割れるか（数えるだけ）。

    声用の台本で作った音声のときは、字幕の切れ目の所だけで割る（KOE_MODE の注記）。
    """
    if KOE_MODE[0]:
        return koe_kiri_yotei(tx, KOE_MIJIKA[0])
    return kugiri(tx, 0)


def wav_no_koe(path, saitan=0.095):
    u"""1行ぶんの音声の中で、声が出ている区間を順に返す。

    ■ なぜ merged.wav ではなく、1行ずつの音声を見るのか（2026-10-06）

    merged.wav はつなぐときに前後の無音を削っているので、
    どこがどれだけ削られたかが分からない。
    1行ずつの音声は**削る前のそのまま**なので、
    その中の「間」は、台本の「、」「。」とそのまま対応する。

    ここで測った**本当の長さ**を使えば、
    「読む速さはどこでも同じ」という当てずっぽうを捨てられる。
    """
    try:
        # ■ 拾う下限を saitan に合わせる（2026-10-07）
        #
        # ここは 0.05秒で固定だった。そのため saitan を 0.02 に下げても
        # **検出そのものが 0.05秒止まりで、数字が1つも動かなかった。**
        # 息を継がない「、」の切れ目は 0.02〜0.07秒なので、
        # 0.05秒止まりでは半分しか見えない。
        sils = detect_silences(path, NOISE_DB[0], max(0.01, min(0.05, saitan)))
    except Exception:
        return []
    zen = audio_duration(path) or 0.0
    if zen <= 0:
        return []
    nagai = [(x, y) for (x, y) in sils if (y - x) >= saitan]
    out, t = [], 0.0
    for (x, y) in nagai:
        if x > t + 0.02:
            out.append((t, x))
        t = max(t, y)
    if zen > t + 0.02:
        out.append((t, zen))
    return out


MATOME_JOUGEN = 8          # 1つの区間にまとめる切れはしの上限（暴走よけ）

# 切れはし(「、」ごと)1つ1つの、測った長さ（秒）。(本文, 秒) の並び。
#
# ■ なぜ要るか（2026-10-07）
#
# 1行ずつの音声で測った長さを、はじめは**文の切れ目にしか**使っていなかった。
# その結果 place_in_chunk（文の頭）は 最大0.25秒まで良くなったのに、
# **「、」の切れ目は 最大0.96秒のまま**だった。
# split_by_kuten が、文の中を**文字数の比**で割っていたから。
#
# ■ 文まるごとの本文では引けない（一度しくじった）
#
# はじめは (文の本文, 割合) で持たせたが、split_by_kuten に届く時点で
# 本文はすでに細かく割られていて、**一度も一致しなかった**。
# 数字が1つも変わらず、それで気づいた。
# いまは**切れはしの本文**で引く。割り方が変わっても引ける。
#
# 同じ本文が何度も出てきたときは、**前から順に**使う。
JISSOKU_KOMA = []
KOMA_TSUKATTA = [0, 0]     # 「、」の割り方: [測った値を使った枚数, 文字数で割った枚数]
KOMA_JISSOKU = []          # 1枚ごとに「測った長さで割ったか」。koma_awase が見る
KUTEN_NASHI = [0]          # 句読点の無い所で切った字幕の数（0 でなければ必ずずれる）

# 測った見当を、本物の「間」へ寄せるときに許す動き（秒）。
#
# 当てずっぽうの見当は大きく外れるので 1.6秒まで許していた。
# **測った見当は外れないので、そんなに動かしてはいけない。**
# 大きく許すと、となりの「間」へ吸い寄せられて、かえって悪くなる。
# ■ 0.35 → 1.20 にした（2026-10-11・本人「同じところでずれています」）
#
# 本人の実例を計算したら、ここが塞いでいた。
#
#   前「ルーデウスを敵として潰すのではなく、」 2:17 から 3.33秒
#   次「まず手懐けにいったというわけです。」   声は 2:19.32 から
#   → 切れ目が **1.01秒 遅い**
#
# その区間は「測れた」扱いなので窓が 0.35秒。正しい「間」は 1.01秒 先、
# **窓の外**なので寄せられなかった。測った長さが外れている所では、
# 窓が狭いほど直しようがなくなる。
#
# 材料で測ったら、0.70 / 1.20 / 1.60 のどれも **0.35 と1桁も変わらなかった**。
#
#   0.35  最大 1.09 / 1.27 / 1.00秒   0.45秒超 5% / 4% / 2%
#   0.70  （同じ）
#   1.20  （同じ）
#   1.60  （同じ）
#
# 材料では測れた所の測定が正しいので、0.35秒より遠くへ寄せる必要が
# 一度も起きない＝**無害**。本人の 1.01秒 だけが通るようになる。
#
# （これまで試した直しは全部ここで害が出た。害の出ない形はこれだけだった。
#   「1枚ずつ近くの無音へ戻す」最大 2.62秒まで悪化 /
#   「最後に全部を声の始まりへ合わせ直す」0.45秒超 5/6/3%）
JISSOKU_TOL = [0.35]



# 段落のうち「1行ずつの音声で測れた」割合。1.0 なら全部（ふだんはこれ）。
#
# ■ なぜ要るか（2026-10-10・検査が本物より易しかった、その2）
#
# 検査の材料は、かたまり1つ1つに重ならない背番号を付けている。
# そのおかげで突き合わせが一対一で決まる（それは要る）が、
# **副作用として「この「、」で声が止まったか」が毎回必ず分かる。**
# 本物はそうではない。本人の第6回のログは
#
#     15/54 の段落は、1行ずつの音声で文の長さを実測しました
#
# **7割の段落は、止まったかどうかが分からない。**
# 分からない所での切り方を直しても、検査では何も変わらないか、
# むしろ良い数字が出る（検査では分かるのが当たり前なので、
# 分かる前提の仕組みが有利になってしまう）。
#
# ここで「測れた段落の割合」を落とせるようにして、
# 本物と同じ 15/54 の条件でも測れるようにする。
# 乱数は使わない。何番目の段落を測れたことにするかは順番で決める
# （同じ材料なら必ず同じ結果になるように）。
JISSOKU_WARI = [1.0]
JISSOKU_BAN = [0]

# 字幕をつないでよい上限の文字数（2行に折り返して収まる数）。
# 見た目.txt から出す。1920x1080・字幕の大きさ11・2行 なら 36。
JIMAKU_UE = [34]

# ■ 「声の中に落ちた切れ目を消すためだけ」の、もう一段上の上限（2026-10-15）
#
# 材料で理由を数えたら、残っていた「声の途中で切り替わり」はこうだった。
#
#     声の中 43枚 ── 2行に入らない 40枚 / 錨 3枚 / 間の中 0枚
#
# **9割が上限 36文字に引っかかって消せなかったもの。**
# 間の中の判定は1枚も嘘をついていなかった（0枚）。つまり
# 残っていた原因は、置き方ではなく **つなげなかったこと** だった。
#
# ■ 上限を上げられるようになった理由
#
# 前はここを上げられなかった。fit_to_box が2行に入らないとき
# **わざと3行目を許す**作りで、見た目が崩れたからである
# （測って取り下げた、と ずれ検査 のメモに残してある）。
# v158 で本人の指定どおり3行目をやめ、**行を増やさず縮める**ようにした。
# だから今は、上げたぶんは「その字幕だけ文字が少し小さくなる」で済む。
#
# 上げるのは **声の中に落ちた切れ目を消すときだけ。** ふだんは 36 のまま。
# 本人は「字幕の長さはいい感じです」と言っているので、全体は長くしない。
#
#   36文字 … 98px（ふだん）
#   44文字 … 2行で22文字 ＝ 82px（84%）。読める範囲
#
# 本人の優先順位はこう書かれている。
#   > まずは音ズレを完璧に修正できないと始まらないので
#   > そこを重点的に進めてください
# **少し小さい字と、声の途中で切り替わること**なら、前者を採る。
JIMAKU_TSUNAGU = [44]


def koe_to_awaseru(moji, dur):
    u"""切れはしの文字数と、測った声の区間を、順番を保って対応づける。

    ■ 「数がぴったり合ったときだけ使う」をやめた理由（2026-10-07）

    前はこうしていた ──
    「、」で割った数と、声の区間の数が**ぴったり同じときだけ**実測を使う。

    本人の第6回のログ:

        15/54 の段落は、1行ずつの音声で文の長さを実測しました

    **54段落のうち15段落しか使えていない。** 残り39段落は
    文字数で割る当てずっぽうに落ち、本人の画面で 2.08秒ずれていた。

    理由は単純で、**読み上げは「、」で必ず息を継ぐわけではない。**
    1か所でも継がなければ数が合わず、その段落まるごと実測を捨てていた。
    1段落に「、」が4つあれば、4回とも継ぐ確率は 0.73**4 ≒ 0.28。
    **ぴったり一致を求めるかぎり、7割の段落は救えない。**

    いまは数が合わなくてよい。切れはしと声の区間を、
    **順番を崩さずに**対応づける（どちらが多くてもよい）。

      ・声の区間が少ない  → 息を継がなかった所。1区間に数個の切れはしが入る
      ・声の区間が多い    → 言葉の途中で切れた所。数区間で1つの切れはしになる

    対応のしかたは、**文字数から予想した長さにいちばん近いもの**を選ぶ。
    選んだあとの長さは**測った値**を使う。
    文字数は「どう区切るか」を決めるためだけに使い、
    長さそのものは当てずっぽうにしない。

    ■ ここでも「位置」は決めない

    返すのは長さだけ。位置はこのあと merged.wav の本物の間へ寄せるときに決まる。
    「対応がついたこと」を位置の証拠には使わない。
    （「ちょうど k-1個あったから確定」で 9.6秒ずらした失敗をくり返さない）
    """
    k, m = len(moji), len(dur)
    if k <= 0 or m <= 0:
        return None
    zen_d = float(sum(dur))
    zen_c = float(sum(moji))
    if zen_d <= 0 or zen_c <= 0:
        return None
    cm, cd = [0] * (k + 1), [0.0] * (m + 1)
    for i, x in enumerate(moji):
        cm[i + 1] = cm[i] + x
    for j, x in enumerate(dur):
        cd[j + 1] = cd[j] + x
    INF = float("inf")
    best = [[INF] * (m + 1) for _ in range(k + 1)]
    kara = [[None] * (m + 1) for _ in range(k + 1)]
    best[0][0] = 0.0
    for i in range(k + 1):
        for j in range(m + 1):
            if best[i][j] == INF:
                continue
            for a in range(1, min(MATOME_JOUGEN, k - i) + 1):
                for b in range(1, min(MATOME_JOUGEN, m - j) + 1):
                    if a > 1 and b > 1:
                        continue          # 多対多は許さない（対応が曖昧になる）
                    ch = cm[i + a] - cm[i]
                    dd = cd[j + b] - cd[j]
                    nedan = best[i][j] + abs(dd - zen_d * ch / zen_c)
                    if nedan < best[i + a][j + b]:
                        best[i + a][j + b] = nedan
                        kara[i + a][j + b] = (i, j, a)
    if best[k][m] == INF:
        return None
    out = [0.0] * k
    iki = [False] * k           # その切れはしのあとで、本当に声が止まったか
    i, j = k, m
    while i > 0 or j > 0:
        pi, pj, a = kara[i][j]
        dd = cd[j] - cd[pj]
        ch = cm[i] - cm[pi]
        for q in range(a):
            out[pi + q] = dd * (moji[pi + q] / float(ch)) if ch else dd / a
        iki[pi + a - 1] = True   # かたまりの最後だけが、本物の切れ目
        i, j = pi, pj
    return out, iki


def jissoku_wariai(path, moji, saitan=0.095, koma=None):
    u"""1行ぶんの音声から、切れはしそれぞれの「本当の長さの割合」を返す。

    moji は切れはしごとの文字数の並び。koma は「文ごとの切れはしの数」。
    数が合わなくても答える。

    ■ 段落まるごとで対応づけると、1つ食いちがうと最後まで響く（2026-10-07）

    作った材料の段落2で、**正解 24.79 / 26.33 は
    測った区間の切れ目 24.85 / 26.39 とぴったり一致していた。**
    つまり測定は正解を持っていたのに、出来た動画は 23.82 / 25.66 で、
    0.97秒 早かった。段落全体をいっぺんに対応づけたので、
    **どこか1つの食いちがいが、そこから先をまるごとずらしていた。**

    文の切れ目（「。」）は place_in_chunk が別に正確に出している（最大0.25秒）。
    そこで**文ごとに区切って**対応づける。
    食いちがってもその文の中だけで済み、次の文には響かない。
    """
    if not JISSOKU_TSUKAU[0]:
        return None
    # 測れた段落の割合を落とす（検査で本物と同じ条件を作るため）
    JISSOKU_BAN[0] += 1
    n, w = JISSOKU_BAN[0], JISSOKU_WARI[0]
    if w < 1.0 and int(n * w) <= int((n - 1) * w):
        return None
    # 声用の台本の音声は、長い間（「。」の間）でだけ区切る。短い息継ぎは切れはしの中
    koe = wav_no_koe(path, max(saitan, KOE_SAITAN[0]) if KOE_MODE[0] else saitan)
    if not koe or not moji:
        return None
    # 切れはし q の長さ = 声の長さ + そのうしろの間（次の声までの空き）
    nagasa = []
    for i, (a2, b2) in enumerate(koe):
        tsugi = koe[i + 1][0] if i + 1 < len(koe) else b2
        nagasa.append(max(0.01, tsugi - a2))

    # ■ 文ごとに区切って対応づけるのは、実測で悪くなった（2026-10-07）
    #
    #   段落まるごと … 最大 0.96秒 / 平均 0.22 / 0.3秒超 14%
    #   文ごと       … 最大 1.81秒 / 平均 0.24 / 0.3秒超 16%
    #
    # 文の区切りを声の区間に合わせる所で取りちがえると、
    # その文の中が丸ごとずれるため。段落まるごとのほうが安定していた。
    # （思いつきが良さそうでも、測って悪ければ入れない）
    kekka = koe_to_awaseru(list(moji), nagasa)
    if not kekka:
        return None
    naga, iki = kekka
    kei = float(sum(naga))
    if kei <= 0:
        return None
    return [x / kei for x in naga], iki


def koe_no_jiku(a0, b0, sils):
    u"""a0〜b0 を「声が出ている時間」の物差しに直す道具を作る。

    ■ なぜ要るか（2026-10-06・残っていたずれの正体）

    切れ目の見当は「文字数の比」で置いていた。
    これは **読む速さも、間の長さも、どこでも同じ** という前提だが、
    実際には「、」の息継ぎは 0.1〜0.35秒、「。」のあとは 0.3〜0.85秒ある。
    長い段落では、この間の積み重ねだけで 1.5〜2秒 ずれる。
    そこへ「近くの長い間に寄せる」をかけるので、
    **1つ隣の間に吸い寄せられて、その段落がまるごとずれた。**

    間を除いた「声の長さ」で測れば、間の長短に振り回されない。

    戻り値 (koe, modosu)
        koe(t)    … a0 から t までに、声が出ていた秒数
        modosu(x) … 声が x 秒ぶん出たところの、本当の時刻
    """
    naka = [(max(a0, x), min(b0, y)) for (x, y) in (sils or [])
            if y > a0 and x < b0 and y > x]
    naka.sort()
    # 累積: 区間の始まりごとに「そこまでの声の長さ」
    tsugi, kei, hyou = a0, 0.0, []
    for (x, y) in naka:
        if x > tsugi:
            hyou.append((tsugi, x, kei))
            kei += x - tsugi
        tsugi = max(tsugi, y)
    if tsugi < b0:
        hyou.append((tsugi, b0, kei))
        kei += b0 - tsugi
    if kei <= 0:
        # 声がまったく無い（ありえないが、0で割らない）
        return (lambda t: t - a0), (lambda x: a0 + x), max(1e-6, b0 - a0)

    def koe(t):
        if t <= a0:
            return 0.0
        for (x, y, c) in hyou:
            if t < x:
                return c
            if t <= y:
                return c + (t - x)
        return kei

    def modosu(v):
        v = min(max(v, 0.0), kei)
        for (x, y, c) in hyou:
            if v <= c + (y - x):
                return x + (v - c)
        return b0

    return koe, modosu, kei


def mitsumori(a0, b0, moji, sils):
    u"""切れはしの文字数から、切れ目の見当をつける。

    **「声が出ている時間」で割る。** 間の長さに振り回されないため。
    声が見つからないときだけ、前までどおり時間そのもので割る。
    """
    kei_moji = float(sum(max(1, m) for m in moji)) or 1.0
    _koe, modosu, kei = koe_no_jiku(a0, b0, sils)
    out, cum = [], 0.0
    for m in moji[:-1]:
        cum += max(1, m)
        out.append(modosu(kei * (cum / kei_moji)))
    return out


# ■ 切れはしがもらう尺の床 ─ **比例配分の何割までなら削ってよいか**
#
# （2026-10-13・本人「次の字幕のセリフを五つか六つくらいは言葉を発してから
#   切り替わる。ただ、その後ろのセリフは音ずれが発生しない」）
#
# 本人の動画を数えたら、原因がはっきり出た。
#
#   前 057  3.33秒 / 18文字 =  5.4字/秒   ← 余裕がありすぎる
#      058  0.83秒 / 17文字 = 20.5字/秒   ← **物理的に不可能**
#      2枚あわせて 4.16秒 / 35文字 = 8.4字/秒  ← 合計は正しい
#      059 は章カード（動かせない錨）→ **だから後ろはずれない**
#
# **17文字を0.83秒で読むことはできない。** 合計は合っていて、
# 割り方だけが壊れている。切れ目が1.2秒遅いぶん、前の字幕が居座り、
# 次の字幕の声が五つ六つ鳴ってから切り替わる。錨で必ず戻るので
# そこから先はずれない ── 本人の言葉そのまま。
#
# 前の歯止めは `mae2 + 0.12` の**固定0.12秒**で、文字数を見ていなかった。
# だから17文字に0.83秒を渡せた。
#
# 床は「文字数÷6.46」ではなく **そのかたまりの中での比例配分の何割か**
# にする。話す速さに左右されず、合計が必ず収まる（割×全体 ≤ 全体）。
#
# 値はきつい材料（偽の寄せ先あり・3乱数）で振って決めた。
# 「比例配分の最低」は、材料 0.28 ／ 本人の実測 0.32（058番）で**ほぼ一致**。
# 材料がはじめて本人の不具合を数字で再現した。
#
#   床 0.12(前) 候補0.085 … 最大3.24 平均0.34 15.6% ／ 最低0.28 0.6未満13枚
#   床 0.80     候補0.18  … 最大2.80 平均0.31 14.2% ／ 最低0.67 0.6未満 0枚
#   床 0.90     候補0.18  … 最大2.70 平均0.29 14.0% ／ 最低0.75 0.6未満 0枚  ← これ
#   床 0.95     候補0.18  … 最大1.88 平均0.29 15.3% ／ 最低0.79
#
# 0.95 は最大がいちばん良いが、0.45秒超が1.3ポイント悪くなる。
# 寄せる自由が5%しか残らず、「寄せない」に近づくため。
SAITEI_WARI = [0.90]

# 寄せ先の候補にする無音の最短。言葉の途中の閉鎖（「ッ」や破裂音は
# 0.09〜0.15秒）を候補に入れると、そちらへ吸い寄せられる。
KOUHO_SAITAN = [0.18]

# 寄せ先が1つも無かった段落の境目**だけ**、ここまで短い無音にも降りる。
#
# ■ 降りるときの窓は、本番の窓(mado=1.5秒)ではなく、この狭い窓（2026-10-18）
#
# 最初 mado のまま降りたら、つなぎ目の狭い材料で**悪くなった**。
#   乱数2 錨の最大ずれ 1.47秒 → 2.75秒 / 乱数3 0.52秒 → 1.18秒
# 1.5秒先の「言葉の途中の息つぎ」まで候補に入り、そちらへ吸い寄せられる。
# 上の KOUHO_SAITAN の注意書きとまったく同じ失敗を、
# 「寄せ先ゼロのときだけ」という条件を付けただけで繰り返していた。
#
# 削られて 0.18秒 を下回ったつなぎ目は、**見当のすぐ近くにある。**
# 比例配分の見当は前後の錨が合っていれば数十分の1秒しか外れない。
# だから窓を狭くすれば、外した時の損も窓の幅までで止まる。
YOBI_SAITAN = [0.12]
YOBI_MADO = [0.35]

# ■ 段落の境目を1つずつ書き出す（2026-10-18・本人の指定）
#
#   > ずれ方の測定方法がわかりませんが、字幕ごとに始まりと終わりで
#   > 同じ画像が使われているのかで測定できればいいかなと思います
#
# その測り方では**何も測れません。** 絵は1字幕につき1枚で、
# 絵と字幕は必ず同じ瞬間に切り替わる作りなので、始まりと終わりは
# いつも同じ絵です（実測 0.003秒。ログの「○ 同じコマで切り替わっています」）。
#
# 本人が見ているのは「字幕と絵の組が、声に対して早い/遅い」。
# そのうち**段落の境目(錨)だけは、あとの工程が一切動かせません。**
# つまり外れたら誰も直せない。だから**ここを1行ずつ書き出す。**
#
# 書き出すのは、文字数から出した見当・寄せた先・動かした量・寄せ先の種類。
# これを貼ってもらえれば、どの境目がなぜ外れたかが分かる
# （「測れるようにしてから直す」── メモリ14.73節）。
KUGIRI_LOG = []

# 分類に使うため、最後に使った無音の表を覚えておく。
SILS_SAIGO = []

# ■ 「間の右端へそろえる」を切る旗（A/B で測るためだけ）
#
# MS_MIGIBATA=0 で切れる。既定は入り。
# 値を決めるためではなく、**入れた効果を数字で見せるため**に置いている。
MIGIBATA = [os.environ.get(u"MS_MIGIBATA", u"1") != u"0"]


def ma_ni_yoseru(exp, naka, a0, b0, moji, tol=1.6, kuten=None):
    u"""文字数で割った切れ目(exp)を、本物の「間」(naka)へ寄せる。

    naka … (時刻, 間の長さ) の並び。時刻の順。
    moji … a0〜b0 の間にある切れはしの文字数（len(exp)+1 個）
    tol  … これ以上遠い寄せは採らない

    ■ ここを1つにまとめた理由（2026-10-06）

    同じ仕事を2か所でやっていて、**片方だけが間違っていた。**

      koma_awase    … 遠すぎる寄せを tol で捨て、残りを割り直す（正しい）
      place_in_chunk… 「ちょうど要る数だけ無音があれば、位置を見ずに確定」
                       という別の決め方（**これが本人のずれの原因**）

    実測した例（作った材料・段落24）
        本当の文の切れ目        418.45 / 427.90
        文字数で割った目安      418.07 / 426.88  ← もともと十分近い
        「ちょうど2個」で確定   415.14 / 418.33  ← **9.6秒 早い**

    「数が合うこと」は、位置が合っている証拠にならない。
    0.32秒以上の間がたまたま2つあっただけで、1つは「、」の息継ぎだった。
    そして、ここで決まった切れ目は**錨として固定される**ので、
    あとの koma_awase では直せない。だから段落まるごとずれ、
    次の段落の頭で戻る ─ 本人の「その区間だけずれる」はこれ。
    """
    if not exp:
        return []
    kimari = {}
    if naka:
        # 窓(tol)はDPの中で効かせる。ここで後から弾くのではもう遅い。
        atta = nagasa_awase(exp, naka, kuten=kuten, tol=tol)
        if atta:
            # ① 遠すぎない寄せだけ採る。
            #
            # **正直に書いておく: この線は、いまの検査では一度も働いていない。**
            # 作った材料で数えたところ、弾いた回数は 0。
            # tol を外しても数字は変わらなかった（壊して確かめた）。
            # それでも残してあるのは、これが「調整した値」ではなく
            # **歯止め**だから。1つの切れ目が何秒も飛ぶのは、
            # どんな理由があっても作りの誤りで、そのまま通してはいけない。
            # （「ちょうど k-1個なら確定」も、壊れるまでは安全に見えていた）
            for t, (mae, ato) in enumerate(zip(exp, atta)):
                if ato is not None and abs(ato - mae) <= tol:
                    kimari[t] = ato
    # ② 寄せられなかった切れ目は、**寄せた所から割り直す。**
    #
    # もとの見積もりは、まるごとを文字数で割ったもの。
    # 途中が実際の「間」に寄ったのに、残りを古い見積もりのまま置くと、
    # そこだけ取り残されて 1秒以上ずれる（実測）。
    teiten = [(-1, a0)] + sorted(kimari.items()) + [(len(exp), b0)]
    for p2 in range(len(teiten) - 1):
        (ia, ta), (ib, tb) = teiten[p2], teiten[p2 + 1]
        if ib - ia < 2:
            continue
        # ■ 割り直しに使う重みは、**文字数より exp の間隔**（2026-10-10）
        #
        # exp は、測れた所では「1行ずつの音声で測った長さ」から来ている。
        # ここを文字数で割り直すと、**測った中身をその場で捨てていた。**
        #
        # 寄せを1つずつ断れるようにしたとたん、これが表に出た。
        # 前は「候補が足りなければ丸ごとあきらめる」ので exp がそのまま
        # 残っていたが、断れるようにしたら、断った切れ目が
        # 文字数での割り直しに落ちるようになった。
        # 実測ありの乱数3で 0.74秒 → 1.54秒（不合格）になったのがこれ。
        #
        # exp の間隔で割れば、寄せたぶんのずらしは吸収しつつ、
        # 測った中身は残る。間隔が取れないときだけ文字数に戻る。
        hidari = exp[ia] if ia >= 0 else a0
        migi = exp[ib] if ib < len(exp) else b0
        ten = [hidari] + [exp[q] for q in range(ia + 1, ib)] + [migi]
        haba = [ten[k + 1] - ten[k] for k in range(len(ten) - 1)]
        if len(haba) == ib - ia and min(haba) >= 0 and sum(haba) > 0.01:
            w = [max(0.001, x) for x in haba]
        else:
            w = [max(1, moji[q]) for q in range(ia + 1, ib + 1)]
        kei = float(sum(w))
        t3 = ta
        for q in range(ia + 1, ib):
            t3 += (tb - ta) * w[q - ia - 1] / kei
            kimari[q] = t3
    # ■ 順番を守り、**どの切れはしにも比例配分の床を残す**
    #
    # 前は固定 0.12秒 だったので、17文字に0.83秒を渡していた。
    # いまは「その切れはしが文字数から見てもらうべき尺」の
    # SAITEI_WARI 割を必ず残す。割×全体 ≤ 全体 なので必ず収まる。
    zen = max(0.001, b0 - a0)
    kei_m = float(sum(max(1, m) for m in (moji or []))) or 1.0

    def yuka(q):
        u"""切れはし q が最低もらう尺。"""
        if not moji or q >= len(moji):
            return 0.12
        return max(0.12, zen * max(1, moji[q]) / kei_m * SAITEI_WARI[0])

    out, mae2 = [], a0
    for t in range(len(exp)):
        v = kimari.get(t, exp[t])
        v = max(v, mae2 + yuka(t))                 # 左の切れはしに床を残す
        nokori = sum(yuka(q) for q in range(t + 1, max(t + 2, len(moji or []))))
        v = min(v, b0 - nokori)                    # 右ぜんぶに床を残す
        v = max(v, mae2 + 0.12)                    # 順番は必ず守る
        out.append(v)
        mae2 = v
    return out


def koma_awase(slots, ikari, sils, tol=1.6, saitan=None):
    u"""文字数で割った切れ目を、本物の「間」に寄せ直す。

    ■ なぜ要るか（v130 でもまだ字幕がずれていた）

    時刻表が「① 音声＋subtitle.srt」でも、ずれは残っていた。
    理由は、**合っているのは 1行ずつの音声の境目(54か所)だけ**だから。

        1行ずつの音声     54個   ← 実測。ここは正確
          ↓ refine_cues（文字数で割る）
        字幕             180本   ← ここから推測
          ↓ split_by_kuten（文字数で割る）
        絵と字幕の区切り  267枚   ← ここも推測

    VOICEPEAK は一定の速さで読む、という前提で文字数の比で割っていたが、
    実際には「、」「。」で息を継ぐし、語によって速さも変わる。
    1つの段落の中で 0.5〜1.5秒ずれるので、**段落の頭だけ合っていて、
    途中の字幕が声より早く出たり遅れたりする。**

    ■ 直し方

    実測の境目（錨）は動かさない。その間に入った切れ目だけを、
    merged.wav に本当にある「間」へ寄せる。
    順番は保ち、寄せ先が無い切れ目は文字数の比のまま置く。

    ■ 2つの数字は、作った材料で実測して決めた（2026-10-05・ずれ検査.py）

    本物と同じ形（1行ずつの音声54個・「、」で267枚に割れる）の材料を作り、
    出来上がった動画の音そのものと字幕を突き合わせて測った。

        saitan 0.10 / tol 0.9 … いちばん大きいずれ 1.17秒 / 0.3秒超が 15%
        saitan 0.04 / tol 1.6 … いちばん大きいずれ 0.32秒 / 0.3秒超が  2%

    **効いたのは saitan のほう。** 「、」のあとの息継ぎは 0.06〜0.25秒しかなく、
    0.10秒で切り捨てていたので、**寄せ先そのものが無かった。**
    そこを 0.04秒まで拾うと、0.3秒を超えるずれが 47枚 → 1枚になった。
    残った1枚は tol で弾かれていたので、1.6秒まで許して 0枚。

    平均 0.15秒 残るが、これは LEAD（字幕を声の 0.12秒前に出す）の設計ぶん。
    """
    if len(slots) < 2 or not sils:
        return slots, 0, 0.0
    # 切れ目の時刻をならべる
    kugiri = [slots[0][0]]
    for (st, du, _tx) in slots:
        kugiri.append(st + du)
    n = len(kugiri)
    # 錨＝実測から来た切れ目。ここは動かさない
    ik = sorted(ikari or [])

    def is_ikari(t):
        return any(abs(t - x) <= 0.06 for x in ik)

    tomeru = [True] + [is_ikari(kugiri[i]) for i in range(1, n - 1)] + [True]
    # 寄せ先の候補。「間」の終わりの少し手前＝次の声が出る直前。
    # 長さも覚えておく（短い間は、言葉の途中の途切れかもしれない）。
    if saitan is None:
        saitan = KOUHO_SAITAN[0]
    ma = [(max(a + 0.02, b - LEAD), b - a) for (a, b) in sils if (b - a) >= saitan]
    ma.sort()
    ugokashi, ichiban = 0, 0.0
    i = 0
    while i < n - 1:
        if not tomeru[i]:
            i += 1
            continue
        j = i + 1
        while j < n and not tomeru[j]:
            j += 1
        if j >= n or j - i < 2:
            i = j
            continue
        # i と j は動かさない。その間の (j-i-1) 個を寄せる
        a0, b0 = kugiri[i], kugiri[j]
        naka = [(t, L) for (t, L) in ma if a0 + 0.25 < t < b0 - 0.25]
        # ■ 見当の作り直しが、測った長さを捨てていた（2026-10-07・ここが本丸）
        #
        # ここは無条件に**文字数から見当を作り直して**いた。
        # そのため split_by_kuten が 1行ずつの音声で測った長さを入れても、
        # **この行で丸ごと捨てられ、数字が1つも変わらなかった。**
        # （measured を入れても 0.96秒のまま動かず、それで気づいた）
        #
        # 測って割った所は、slots の時刻そのものが答えなので、それを使う。
        # 寄せ幅も小さくする。測った見当を 1.6秒も動かす理由は無い。
        jis_koko = all(KOMA_JISSOKU[i + q] for q in range(0, j - i)) \
            if len(KOMA_JISSOKU) >= j else False
        if jis_koko:
            exp = list(kugiri[i + 1:j])
            tol_koko = min(tol, JISSOKU_TOL[0])
        else:
            # 測れていない所だけ、今までどおり文字数で割り直す
            moji0 = [max(1, len(slots[i + q][2])) for q in range(0, j - i)]
            exp = mitsumori(a0, b0, moji0, sils)
            # ■ 窓を絞るのは、測って悪かった（2026-10-10・2回測った）
            #
            # 「長い間に乗せる値打ちが『、』で2.55秒・『。』で6.75秒ぶん
            #   あるので、窓が 1.6秒では窓いっぱいまで飛ぶ」── 筋は通る。
            # 絞って測った。**断れるDPにしたあとで、もう一度測り直した。**
            #
            #   窓 0.30 … 0.45秒超 11% / 10% /  8%   平均 0.24
            #   窓 0.45 …            10% /  8% /  6%        0.22
            #   窓 0.70 …             3% /  6% /  2%        0.19
            #   窓 1.00 …             1% /  4% /  1%        0.18
            #   窓 1.6  …             1% /  3% /  1%        0.18  ← これ
            #
            # **絞るほど悪くなった。** 遠くても本物の「間」に寄せたほうが、
            # 文字数の見当のまま置くよりましだった。
            # 窓 0.70 だけは最大値を 0.97秒に抑えるが、0.45秒を超える枚数が
            # 3倍になる（288枚中 4枚 → 12枚）。本人が気づくのは枚数のほうなので、
            # 枚数を採る。**つまみを増やさず、tol をそのまま窓にする。**
            tol_koko = tol
        # 言葉の途中の途切れ(0.03〜0.12秒)まで候補に入れると、そちらへ
        # 吸い寄せられてかえって悪くなる。**長い間ほど切れ目らしい**ので、
        # 要る数の何倍かだけ、長いものから残してから位置で並べ直す。
        # 切れはしの文字数。**添字は i から**。
        # 前は slots[i+1+q] を見ていて、1つうしろの字幕の文字数で
        # 割っていた（切れ目 kugiri[i+1+q] の手前の切れはしは slots[i+q]）。
        moji = [max(1, len(slots[i + q][2])) for q in range(0, j - i)]
        # その切れ目の手前の字幕が「。」で終わっていれば、文の切れ目
        kuten = [owari_bun(slots[i + q][2]) for q in range(0, j - i - 1)]
        kimari = ma_ni_yoseru(exp, naka, a0, b0, moji, tol=tol_koko, kuten=kuten)
        for q, t3 in enumerate(kimari):
            if abs(t3 - exp[q]) > 0.05:
                ugokashi += 1
                ichiban = max(ichiban, abs(t3 - exp[q]))
            kugiri[i + 1 + q] = t3
        i = j
    # 順番が入れ替わらないようにだけ見る
    for t in range(1, n):
        if kugiri[t] <= kugiri[t - 1] + 0.12:
            kugiri[t] = kugiri[t - 1] + 0.12
    out = []
    for t, (_st, _du, tx) in enumerate(slots):
        out.append((kugiri[t], max(0.12, kugiri[t + 1] - kugiri[t]), tx))
    return out, ugokashi, ichiban


# 「声が止まった」と認める間の長さ（秒）。これより短い途切れは、
# 言葉の途中のかすれであって、息継ぎではない。
MA_SAITAN = [0.05]

# ■ 「この切れ目は間の中だからOK」と認める最短（2026-10-12・本人の4件）
#
# 本人が見つけた4つのうち2つは、くっつければ消せる長さだった。
#
#   「それが自称・魔界皇帝、」(11) ＋「キシリカ・キシリス。」(10) = 21文字
#   「そしてルーデウスはそれを破り、」(15) ＋「ベガリットで…」(15) = 30文字
#
# 上限34文字に収まるのに消えていない。つまり **消す前の段で
# 「この切れ目は間の中だから直さなくてよい」と判定されていた。**
#
# その判定に使っていたのが MA_SAITAN = 0.05秒。
# **50ミリ秒は「間」ではない。** 「ッ」の詰まる音や破裂音の閉鎖が
# その長さで、語の途中にいくらでもある（39節）。
# 本当の句読点の「間」は 0.2秒ほどある。
#
# 候補にする最短（0.085）とは役目がちがうので、別の数にする。
# 値は きつい材料（偽の寄せ先あり）で測って決めた。
MA_MITOMERU = [0.18]

# 字幕1枚の最短の長さ（秒）。これより短くなる動かし方はしない。
MIJIKA_SAITAN = [0.45]

# 読み上げの速さ（字/秒・実測）。動かした先が本当らしいかを見るのに使う。
YOMI_HAYASA = [6.46]
# 文字数から出した長さの、何倍までを本当らしいと見るか。
#
# ■ 歯止めが無いと悪くなる（2026-10-11・測った）
#
# 「つなげないなら時刻を声の始まりへ戻す」を入れたとき、
# 戻し先を「直前に無音が終わった所」にしただけでは
#
#   いちばん大きいずれ 1.09/1.27/1.00秒  →  1.95/2.56/2.62秒（不合格）
#
# と**悪くなった。** 長く喋り続けている所では「直前の無音」が
# 何秒も前にあるので、そこまで飛んでしまう。
#
# 戻した先が本当にその字幕の声の始まりなら、
# 前後の字幕の長さは**文字数から出した長さに近くなる**はずなので、
# そこを見て、離れすぎていたら戻さない。
# 測った結果（本物と同じ 15/54 の条件・前 → 後）
#
#   戻さない        最大 1.09 / 1.27 / 1.00秒   0.45秒超 5% / 4% / 2%
#   歯止め 0.60〜1.70  最大 1.69 / 1.71 / 1.24秒          4% / 6% / 3%
#   歯止め 0.70〜1.50  最大 1.36 / 1.27 / 1.24秒          3% / 5% / 2%
#   歯止め 0.80〜1.35  最大 1.36 / 1.27 / 0.91秒          3% / 5% / 2%
#
# 0.80 のほうが材料では良いが、**本人の1件が弾かれる**（比 0.79）。
# 材料には「つなぐと1文字だけ超える」形が入っていないので、
# ここは材料より本人の実例を採る。材料では引き分け。
HONTO_SHITA = [0.70]
HONTO_UE = [1.50]


def jimaku_ue(w, h, mi, hitotsu=0, gyou=0):
    u"""字幕が2行に折り返して収まる文字数。write_ass と同じ数え方。"""
    size = max(24, int(round(min(w, h) / max(6.0, mi[u"字幕の大きさ"]))))
    side = int(w * JIMAKU_YOHAKU[0])
    per = hitotsu or int(mi[u"字幕の1行"]) \
        or max(8, int((w - side * 2 - size * 0.25) / float(size)))
    return max(12, per * max(1, gyou or int(mi[u"字幕の行数"])))


# ■ 「つなげない切れ目を、間まで動かして割り直す」は測って悪かった
#   （2026-10-10・ma_ni_warinaosu として作り、外した）
#
# 最大値を作っていたのは「2行に入らないので消せなかった切れ目」で、
# それは材料で確かに特定できた（上位8件のうち7件）。
# そこで2枚ぶんの本文を合わせ、本物の「間」にいちばん近い「、」で
# 割り直す形にした。筋は通っていたが、実測はこうだった。
#
#   入れない … 0.45秒超 1% / 3% / 1%   最大 0.80 / 1.20 / 1.59
#   入れる   … 0.45秒超 4% / 3% / 4%   最大 1.37 / 1.19 / 1.95
#
# **どの乱数でも悪くなった。** 切れ目を動かすと、その前後の字幕の
# 長さが変わり、そこから先の割り振りがずれていく。
# 「消す」は時刻を1つも動かさないので安全だが、「動かす」は違う。
# 最後の合わせ直しで、1つの切れ目を動かしてよい幅（秒）。
UGOKASU_UE = [2.00]


def koe_ni_awaseru(slots, sils, ikari):
    u"""**最後に、全部の切れ目を本物の声の始まりへ合わせ直す。**

    ■ なぜ作り直したか（2026-10-11・本人「同じところでずれています」）

    それまでは「おかしい切れ目を1枚ずつ見つけて、近くの無音へ戻す」
    をやっていた。本人の実例で計算すると、歯止めの線すれすれ
    （比 0.79 / 線 0.70）でしか通らない。前の字幕の開始が 0.4秒
    ちがえば弾かれる。**確実ではない。**

    **1枚ずつ近くを見るやり方そのものが弱い。**
    近くに別の「間」があれば、そちらに吸い寄せられる。

    測るほうは、もうその答えを持っていた（ずれ実測.py・2026-10-09）。

        「いちばん近い声の始まり」で探すのをやめた。
         字幕も声の始まりも、どちらも時間順に並んでいる。
         **順番を守って対応づければ、取りちがえようがない。**

    **測り方と同じものを、直すほうにも入れる。**
    字幕の切れ目と声の始まりを、順番を保って全体で対応づけ、
    対応がついた切れ目をその声の始まりへ移す。

    動かさないもの:
      ・錨（1行ずつの音声から分かった段落の境目）
      ・対応がつかなかった切れ目（余った「間」は息継ぎなので飛ばす）
      ・動かすと前後が短くなりすぎる所
      ・UGOKASU_UE より遠い所（それは対応づけのまちがい）
    """
    if len(slots) < 2 or not sils:
        return slots, 0
    ik = sorted(ikari or [])

    def ikari_ka(t):
        return any(abs(t - x) <= 0.06 for x in ik)

    # 声の始まり＝無音の終わり。字幕はその LEAD 秒前に出す。
    hajimari = sorted(max(0.0, b - LEAD) for (a, b) in sils
                      if (b - a) >= MA_SAITAN[0])
    if not hajimari:
        return slots, 0
    # 動かす対象は slots[1:] の始まり（最初の1枚の頭は動かさない）
    kugiri = [slots[i][0] for i in range(1, len(slots))]
    n, m = len(kugiri), len(hajimari)
    INF = float("inf")
    # dp[i][j] = 切れ目 i までを、声の始まり j までで説明した最小の合計
    dp = [[INF] * (m + 1) for _ in range(n + 1)]
    kara = [[None] * (m + 1) for _ in range(n + 1)]
    for j in range(m + 1):
        dp[0][j] = 0.0
    for i in range(1, n + 1):
        moto = kugiri[i - 1]
        for j in range(1, m + 1):
            v = dp[i - 1][j - 1] + abs(hajimari[j - 1] - moto)
            k = (i - 1, j - 1)
            if dp[i][j - 1] < v:                 # この「間」は誰にも当てない
                v, k = dp[i][j - 1], (i, j - 1)
            dp[i][j] = v
            kara[i][j] = k
    atta = [None] * n
    i, j = n, m
    while i > 0:
        pi, pj = kara[i][j]
        if pi == i - 1:
            atta[i - 1] = hajimari[j - 1]
        i, j = pi, pj

    # ■ 動かすのは「声の中に落ちている切れ目」だけ（2026-10-11・測って決めた）
    #
    # はじめは対応がついた切れ目を**全部**動かした。悪くなった。
    #
    #   何もしない      最大 1.09 / 1.27 / 1.00秒   0.45秒超 5% / 4% / 2%
    #   全部動かす      最大 1.36 / 1.29 / 1.41秒          5% / 6% / 3%
    #
    # 「、」の7割は声が止まらない所なので、**そこに正しく置かれている
    # 切れ目まで、近くの「間」へ引きずられる。**
    # 直したいのは「声の中で切り替わっている」ものだけ。そこに絞る。
    ma = [(a, b) for (a, b) in sils if (b - a) >= MA_MITOMERU[0]]

    def ma_no_naka(t):
        koe = t + LEAD
        return any(a - 0.03 <= koe <= b + 0.03 for (a, b) in ma)

    atarashii = list(kugiri)
    for q in range(n):
        if atta[q] is None or ikari_ka(kugiri[q]):
            continue
        if ma_no_naka(kugiri[q]):
            continue            # もう「間」に乗っている。動かさない
        if abs(atta[q] - kugiri[q]) > UGOKASU_UE[0]:
            continue
        atarashii[q] = atta[q]
    owari = slots[-1][0] + slots[-1][1]
    saki = slots[0][0]
    for q in range(n):
        lo = saki + MIJIKA_SAITAN[0]
        hi = (atarashii[q + 1] if q + 1 < n else owari) - MIJIKA_SAITAN[0]
        if hi < lo:
            atarashii[q] = max(lo, kugiri[q])
        else:
            atarashii[q] = min(max(atarashii[q], lo), hi)
        saki = atarashii[q]
    ugoita = sum(1 for q in range(n) if abs(atarashii[q] - kugiri[q]) > 0.02)
    out, toki = [], [slots[0][0]] + atarashii + [owari]
    for q in range(len(slots)):
        out.append((toki[q], max(0.12, toki[q + 1] - toki[q]), slots[q][2]))
    return out, ugoita


def koe_no_naka_tsunagu(slots, sils, ikari, ue, ue2=None):
    u"""**声の途中で切り替わる切れ目を、つないで消す。**

    ■ 本人が見ているものを、そのまま消す（2026-10-10）

    本人の言い方はいつも同じだった。

        「ということで」を終わった後に、「今回の動画の内容は」と
         言い始めるぐらいで、字幕・画像共に次のものに切り替わっています

    つまり **切り替わりが「間」ではなく「声の中」に落ちている。**
    どこで切るかを上手く当てようとして7回外した。
    当てるのをやめて、**外れたものを消す。**

    ■ なぜこれで届くのか

    「1行ずつの音声で測れた」のは本人の第6回で 15/54 しかない。
    だから「ここで息を継いだか」は7割の所で分からない。
    ところが **merged.wav の「間」は、いつでも 100% 分かる。**
    7割の所で分からない材料で当てにいくより、
    いつでも分かる材料で**消す**ほうが確かだった。

    ■ 切るのをやめて、つなぐだけ（切れ目は増やさない）

    検査で分かったことがある。細かく切るのは**それ自体が自己修正**で、
    切れ目1つ1つが本物の「間」へ寄せ直される（koma_awase）ので、
    ずれがそこで何度も 0 に戻る。
    先にまとめてしまうと寄せ先が減り、いちばん大きいずれが
    0.97秒 → 1.74秒 と**悪くなった**（本物と同じ 15/54 の条件で実測）。

    だから切るのは今までどおり。**寄せ終わったあとで**、
    「間」に乗らなかった切れ目だけを消す。
    消すと字幕はつながって長くなるので、2行に収まる範囲まで。

    残すもの:
      ・錨（1行ずつの音声から分かった段落の境目）
      ・「。」で終わっている字幕のうしろ（文の切れ目。実測で 0% ずれない）
      ・2行に収まらなくなる所（読めないほうが困る）
    """
    if len(slots) < 2 or not sils:
        return slots, 0, {}
    if ue2 is None or ue2 < ue:
        ue2 = ue
    ik = sorted(ikari or [])
    ma = [(a, b) for (a, b) in sils if (b - a) >= MA_MITOMERU[0]]

    def ikari_ka(t):
        return any(abs(t - x) <= 0.06 for x in ik)

    def ma_no_naka(t):
        # 字幕は声より LEAD だけ先に出す。声が出るのは t + LEAD。
        koe = t + LEAD
        for (a, b) in ma:
            if a - 0.03 <= koe <= b + 0.03:
                return True
        return False

    def koe_no_hajimari(t):
        u"""t の直前で無音が終わった時刻（＝声が出はじめた所）。無ければ None。

        **いまは呼んでいません。** v153 の「1枚ずつ戻す」で使っていたもので、
        測って不採用にしました（下の ■ の (a)）。同じ直しを書き直さないよう、
        歯止め（hontorashii）といっしょに残しています。

        字幕は声より LEAD だけ先に出すので、返すのは「その時刻 − LEAD」。
        """
        koe = t + LEAD
        owari = [b for (a2, b) in ma if b <= koe]
        if not owari:
            return None
        return max(owari) - LEAD

    # ■ 本人の道具とまったく同じ測り方で「声の中か」を見る（2026-10-15）
    #
    # 本人の ずれ実測.py は -35dB / 0.12秒 以上の無音を拾い、
    # 「無音の中なら ○、声の中なら ×」と見ている。**同じものを使う。**
    #
    # ここを ma_no_naka（0.18秒以上）と別に持つ理由はこうである。
    #   ・ma_no_naka は「ここはもう直さなくてよい」と認めるための線。
    #     厳しめ（0.18秒）にしてあり、それで正しかった
    #     （材料で数えて、嘘が0枚だった）
    #   ・こちらは「本人の画面で声の途中に見えるか」の線。
    #     **本人の物差しに合わせる以外にない。**
    ma12 = [(a, b) for (a, b) in sils if (b - a) >= 0.12]

    def koe_no_fukasa(t):
        u"""その切れ目は、声の何秒目に落ちているか（無音の中なら 0）。"""
        koe = t + LEAD
        for (a, b) in ma12:
            if a - 0.02 <= koe <= b + 0.02:
                return 0.0
        mae = [b for (a, b) in ma12 if b <= koe]
        return (koe - max(mae)) if mae else koe

    def tA_owari(x):
        return x[0] + x[1]

    def hontorashii(tx, byou):
        u"""その本文を byou 秒で読むのは本当らしいか（読む速さから見て）。

        **いまは呼んでいません**（koe_no_hajimari と同じく v153 の残り）。
        """
        moji = disp_len((tx or u"").strip())
        if moji <= 0:
            return False
        hoshii = moji / float(YOMI_HAYASA[0])
        return HONTO_SHITA[0] * hoshii <= byou <= HONTO_UE[0] * hoshii

    out, keshita = [list(slots[0])], 0
    # 消せずに残ったものの内訳。**残った理由が言えないと、直せない。**
    nokori = {u"錨": 0, u"間の中": 0, u"「。」のあと": 0, u"2行に入らない": 0}
    # ■ 「2行に入らない」で残した所を、**中身ごと**覚えておく（2026-10-12）
    #
    # ここは機械では直せない所。理由はこうなっている。
    #   ・声の途中で切り替わる切れ目を安全に直す方法は「くっつけて消す」
    #     だけ（時刻を1つも動かさないので）
    #   ・くっつけるには2行の上限（いまは 34文字）に収まらないといけない
    #   ・収まらなければ消せない ＝ 声の途中で切り替わったまま残る
    #
    # 上限を上げれば消せるが、fit_to_box は2行に入らないとき
    # **わざと3行目を許す**作りなので、見た目が崩れる（測って取り下げた）。
    # つまり **台本の文字を1つ減らすのが、いちばん確かで安い直し。**
    # それを本人に頼めるよう、どこを何文字減らせばよいかを出す。
    nokori[u"中身"] = []
    # 本人の画面で「声の途中で切り替わる」ように見える所（残ってしまったもの）
    nokori[u"声の中"] = []
    # 上限を超えてつないだ数（その字幕だけ文字が少し小さくなる）
    nokori[u"縮めてつないだ"] = 0
    for sl in slots[1:]:
        mae = out[-1]
        t = sl[0]
        if ikari_ka(t):
            nokori[u"錨"] += 1
            # 錨でも、声の真ん中に落ちていれば本人の画面には見える。
            # **見えるものは全部言う。** 理由も添える。
            if koe_no_fukasa(t) > 0.15:
                nokori[u"声の中"].append((t, mae[2],
                                        round(koe_no_fukasa(t), 2), 0))
        elif ma_no_naka(t):
            nokori[u"間の中"] += 1
        elif owari_bun(mae[2]):
            nokori[u"「。」のあと"] += 1
        elif not ((mae[2] or u"").strip() and (sl[2] or u"").strip()):
            pass
        elif disp_len(mae[2]) + disp_len(sl[2]) > ue \
                and not (koe_no_fukasa(t) > 0.15
                         and disp_len(mae[2]) + disp_len(sl[2]) <= ue2):
            nokori[u"中身"].append((t, mae[2], sl[2],
                                    disp_len(mae[2]) + disp_len(sl[2])))
            # ■ ここに残ったものが、本人の画面で見えているもの
            #   （2026-10-15・材料で数えて 43枚中 40枚がここだった）
            if koe_no_fukasa(t) > 0.15:
                nokori[u"声の中"].append((t, mae[2],
                                        round(koe_no_fukasa(t), 2),
                                        disp_len(mae[2]) + disp_len(sl[2])))
            # ■ つなげないなら、**時刻だけを声の始まりへ戻す**（2026-10-11）
            #
            # 本人の動画でいちばん大きいずれ（1.01秒）がここだった。
            #
            #   前の字幕「ルーデウスを敵として潰すのではなく、」 18文字
            #   次の字幕「まず手懐けにいったというわけです。」   17文字
            #   つなぐと 35文字 ── **上限34文字を1文字だけ超える**
            #
            # だから消せず、声の途中で切り替わったまま残っていた。
            # （**この35文字の例は、いまは消えます。** 上限は2行ぶんの
            #   36文字になり、さらに「声の中なら 44文字まで」を足した。
            #   2026-10-15・JIMAKU_TSUNAGU。メモリ55節）
            # 本人の言葉「『潰すのではなく』のあと、この字幕と画像のまま
            # 次の音声が始まる」。
            #
            # なぜ寄せられなかったか: その区間は「測れた」扱いなので窓が
            # 0.35秒。正しい「間」は 1.01秒 先なので**窓の外**だった。
            #
            # 「間」そのものは分かっている（1.01秒前に無音が終わっている）。
            # **本文はそのままで、時刻だけその無音の終わりへ戻す。**
            # ■ ここでは何もしない（2026-10-11・v154）
            #
            # 消せないので、数えるだけ。**時刻を動かす直しは2つ試して
            # 2つともやめた。** もう一度書かないように、両方残しておく。
            #
            #   (a) 1枚ずつ、直前に無音が終わった所へ戻す（v153）
            #       → 本人の実例が歯止めの線すれすれ（比 0.79 / 線 0.70）
            #         でしか通らない。前の字幕の頭が 0.4秒ちがえば弾かれる。
            #         歯止めを外すと最大 2.62秒 まで悪化。**確実ではない。**
            #   (b) 最後に全部の切れ目を声の始まりへ合わせ直す
            #       （koe_ni_awaseru）→ 0.45秒超が 5%/6%/3% と悪化。
            #         **関数は下に残してあるが、呼んでいない。**
            #
            # 本人の実例（1.01秒）を通したのは、ここではなく
            # **`JISSOKU_TOL` を 0.35 → 1.20 に広げたこと**。
            # 塞いでいたのは「測れた所の寄せ窓が狭いこと」だった。
            # くわしくは メモリ36節。
            nokori[u"2行に入らない"] += 1
        else:
            if disp_len(mae[2]) + disp_len(sl[2]) > ue:
                nokori[u"縮めてつないだ"] += 1
            mae[1] += sl[1]
            mae[2] = (mae[2] + sl[2]).strip()
            keshita += 1
            continue
        out.append(list(sl))
    return [tuple(x) for x in out], keshita, nokori


def koe_no_naka_ka(t, sils):
    u"""その切れ目は声の真ん中に落ちているか（本人の物差しと同じ測り方）。

    **いまは呼んでいません。** 「声の中に落ちている錨を錨から外す」で
    使っていたもので、測って不採用にしました（くわしくは koma_awase を
    呼ぶ所の注記。最大 0.78秒 → 2.67秒 に悪化し、声の中は1枚も減らず）。
    同じ直しを書き直さないよう、数字と一緒に残しています。

    本人の ずれ実測.py は -35dB / 0.12秒以上の無音を拾い、
    「無音の中なら ○、声の中なら ×」と見ている。**同じものを使う。**
    0.15秒より深く入り込んでいたら、声の中とみなす。
    """
    koe = t + LEAD
    mae = None
    for (a, b) in sils:
        if (b - a) < 0.12:
            continue
        if a - 0.02 <= koe <= b + 0.02:
            return False
        if b <= koe and (mae is None or b > mae):
            mae = b
    return (koe - mae if mae is not None else koe) > 0.15


# ■ 「声の中に残った切れ目を、本物の間へ動かす」は測って不採用
#   （2026-10-15・**入れていません。** メモリ56節）
#
# 実測（1段目・実測54/54・乱数1〜3）
#
#   入れない … 最大 0.92 / 1.27 / 0.78   声の中 30/21/25（直せる 15/14/11）
#   入れる   … 最大 1.66 / 1.77 / 0.78   声の中 26/12/21（直せる 11/ 6/ 7）
#
# **「声の中」は半分に減るのに、いちばん大きいずれは増える。**
# ここに落とし穴がある。動かした先は本物の「間」なので、
# **「声の中か」の測りには、もう引っかからない。**
# ずれていても、測りからは消える。
#
#   数字が良くなったのは、直ったからではなく**隠れたから**だった。
#
# 正解を持っている材料のほうの測り（ずれの秒数）が、それを捕まえた。
# 0.92秒 → 1.66秒。**2つの測りを同時に見ていないと、これは通っていた。**
# 1つの測りだけで良し悪しを決めてはいけない。
UGOKASU_TSUKAU = [False]
# 動かしたあと、前後の字幕に残っていないといけない比例配分の割
UGOKASU_YUKA = [0.70]


def koe_no_naka_ugokasu(slots, sils, ikari):
    u"""**つなげなくて声の中に残った切れ目だけ**を、本物の「間」へ動かす。

    ■ 似た直しを3回やって3回やめている。今回どこが違うのか

      (a) v153「1枚ずつ、直前に無音が終わった所へ戻す」
          → **いつも手前へ**動かしていた。切れ目が声の 0.5秒目に
            落ちているとき、正しい所がその声の頭なのか、次の間なのかは
            向きを決めてから選べるものではない。歯止めの線すれすれしか
            通らず、外すと最大 2.62秒 まで悪化した。
      (b) koe_ni_awaseru「最後に全部の切れ目を声の始まりへ合わせ直す」
          → **正しく置けている切れ目まで**動かした。「、」の7割は声が
            止まらないので、そこへ置かれた切れ目が近くの間へ引きずられた。
      (c) ma_ni_warinaosu「2枚ぶんの本文を合わせて割り直す」
          → 本文の切り方まで変えたので、その先の割り振りが崩れた。

    ここが違うところは3つ。

      ① 触るのは、**本人の物差しで声の中だと出たものだけ**。
         （-35dB / 0.12秒以上の無音の外に落ちている切れ目）
         正しく置けている切れ目には一切触らない。(b) との違い。
      ② 向きを決めない。前後どちらの「間」も候補にして、
         **比例配分（文字数に見合った尺）でいちばん無理のないもの**を選ぶ。
         (a) との違い。
      ③ 本文は1文字も動かさない。(c) との違い。

    歯止め: 動かしたあと、前後どちらの字幕も比例配分 UGOKASU_YUKA 割を
    下回ってはいけない。下回るなら動かさない（今のままにする）。
    **これは調整値ではなく歯止め。** 文字数から見てありえない尺を渡すのは、
    どんな理由があっても作りの誤り。

    戻り値: (slots, 動かした数, いちばん大きく動かした秒数)
    """
    if len(slots) < 2 or not sils or not UGOKASU_TSUKAU[0]:
        return slots, 0, 0.0
    ik = sorted(ikari or [])
    ma12 = [(a, b) for (a, b) in sils if (b - a) >= 0.12]
    # 寄せ先は「間の終わりの少し手前」＝次の声が出る直前（他と同じ置き方）
    kouho = sorted(max(a + 0.02, b - LEAD) for (a, b) in sils
                   if (b - a) >= KOUHO_SAITAN[0])
    if not kouho:
        return slots, 0, 0.0

    def ikari_ka(t):
        return any(abs(t - x) <= 0.06 for x in ik)

    def fukasa(t):
        koe = t + LEAD
        for (a, b) in ma12:
            if a - 0.02 <= koe <= b + 0.02:
                return 0.0
        mae = [b for (a, b) in ma12 if b <= koe]
        return (koe - max(mae)) if mae else koe

    kugiri = [slots[0][0]] + [st + du for (st, du, _t) in slots]
    moji = [max(0.5, disp_len((tx or u"").strip())) for (_s, _d, tx) in slots]
    zen_du = max(0.001, kugiri[-1] - kugiri[0])
    zen_mj = sum(moji) or 1.0
    hayasa = zen_mj / zen_du          # この動画の実際の字/秒

    def wari(q, a, b):
        u"""字幕 q が a〜b をもらったとき、文字数に見合う何割か。"""
        hoshii = moji[q] / hayasa
        return (b - a) / hoshii if hoshii > 0.001 else 1.0

    ugokashi, ichiban = 0, 0.0
    for i in range(1, len(kugiri) - 1):
        t = kugiri[i]
        if ikari_ka(t) or fukasa(t) <= 0.15:
            continue
        a0, b0 = kugiri[i - 1], kugiri[i + 1]
        # ■ 選び方は「いちばん近い間」。比例配分では選べない（測って分かった）
        #
        # はじめは「比例配分がいちばん良くなる間」を選ばせた。
        # **1か所も動かなかった。** 理由はこうである。
        #
        #   前の字幕 20文字 / 3.10秒 ＝ 比 1.00  ← いま（声の中・誤り）
        #   正しい所へ動かすと 2.26秒 ＝ 比 0.73  ← **下がる**
        #
        # 比例配分は「ありえない短さ」を見つける歯止めとしては効くが、
        # **置き場所を選ぶ目には使えない。** 誤った位置のほうが
        # 比例的には行儀よく見えることがある。
        #
        # いま分かっているのは1つだけ ──
        # **この切れ目は声の真ん中にあるので、間違っている。**
        # 間違っていると分かっている所に置いたままにする理由は無い。
        # だから、いちばん近い本物の「間」へ動かす。
        # 比例配分は、動かした先を**断るため**だけに使う（歯止め）。
        yoi_ten, yoi = None, 0.0
        for c in sorted(kouho, key=lambda x: abs(x - t)):
            if c <= a0 + 0.12 or c >= b0 - 0.12 or abs(c - t) > UGOKASU_UE[0]:
                continue
            m = min(wari(i - 1, a0, c), wari(i, c, b0))
            if m < UGOKASU_YUKA[0]:
                continue          # 歯止め。前後どちらかが短すぎになる
            yoi_ten, yoi = c, m
            break
        if yoi_ten is None:
            continue
        ichiban = max(ichiban, abs(yoi_ten - t))
        kugiri[i] = yoi_ten
        ugokashi += 1
    if not ugokashi:
        return slots, 0, 0.0
    for i in range(1, len(kugiri)):
        if kugiri[i] <= kugiri[i - 1] + 0.12:
            kugiri[i] = kugiri[i - 1] + 0.12
    out = [(kugiri[i], max(0.12, kugiri[i + 1] - kugiri[i]), slots[i][2])
           for i in range(len(slots))]
    return out, ugokashi, ichiban


# ■ 「文字数との釣り合いで、乗せる間を選び直す」（2026-10-22）
#
# 本人の screenshot（059「…優しくしたのは、この時、」）から作った。
# 間の右端には乗っているのに尺が釣り合っていない所を、
# 近くの別の間へ乗せ直す。
#
# ■ **1回目は効かなかった。測り方を間違えていたため。**
#
# はじめは「尺」で釣り合いを見ていた。ところが字幕は
# 「次の声が出る 0.12秒前」まで出すので、**尺には後ろの無音が
# まるごと入っている。** そのため「。」のあとの長い間を持つ字幕が
# 「もらいすぎ」と出て、正しい所を動かしにいっていた。
#
#   尺で測る     乱数1 11枚 / 乱数2 14→13枚 / 乱数3 11→**12枚(悪化)**
#   声だけで測る 乱数1 11枚 / 乱数2 14→12枚 / 乱数3 12→11枚
#
# （材料は本人と同じ形＋切れはしの途中にも息継ぎを入れた版。
#   数字は「0.45秒を超えたもの」。悪くなった乱数は無い）
#
# 効き幅は小さい。材料は切れはしの区切りにしか間が無く、
# 「紛らわしい間」が本物ほど多くないため。
# 本人の回では 203枚中 56組が釣り合っていなかった。
WARIAI_NAOSU = [os.environ.get(u"MS_WARIAI", u"1") != u"0"]


def wariai_awase(slots, sils, danraku, mado=0.9):
    u"""**どの間に乗せるか**を、文字数の比で決め直す（2026-10-22）

    ■ 「間の右端」だけでは足りなかった（本人の第6回・添付画像の所）

    本人が screenshot で指した 059

        059  それでは今まで、ヒトガミがルーデウスに優しくしたのは、この時、
        060  このタイミングで言うことを聞いてもらうためだったのか。

    はどちらも「間の右端」に乗っていて、ずれ.txt にも出てこない。
    それでも本人の画面では「この時、」の声の途中で切り替わる。

    数えると理由が出た。**尺が文字数に見合っていない。**

        059  31文字 / 3.65秒 = 8.5字/秒   比例配分の 0.92
        060  27文字 / 3.85秒 = 7.0字/秒   比例配分の 1.11

    つまり切れ目が 0.3秒ほど早い。**間には乗っているが、
    乗る間を1つ間違えている。** 「、」の息継ぎは1文に何度もあるので、
    位置が近いほうへ寄せると、手前の息継ぎに乗ってしまう。

    「声の中か」でも「間の右端か」でも、これは捕まらない。
    捕まるのは**比例配分**だけ。だからここでは位置ではなく
    **文字数との釣り合い**で、乗せる間を選び直す。

    段落の境目（実測で測った所）は動かさない。
    窓は %s秒。遠くの間へ飛ばないための歯止め。
    """ % mado
    if len(slots) < 3 or not sils or not WARIAI_NAOSU[0]:
        return slots, 0, 0.0
    ik = sorted(danraku or [])

    def ikari_ka(t):
        return any(abs(t - x) <= 0.06 for x in ik)

    ma = sorted(max(a + 0.02, b - LEAD) for (a, b) in sils
                if (b - a) >= KOUHO_SAITAN[0])
    # ■ **すでに声の中に落ちている切れ目だけ、短い間まで降りる**（2026-10-23）
    #
    # 本人の第6回に残った2か所は、どちらも
    #   ・声の真ん中に落ちている（すでに壊れている）
    #   ・となりとの釣り合いで「切れ目が 0.6秒 早い」
    # なのに動かなかった。候補にする間を 0.18秒以上に絞っていたため。
    #
    #   4:44  それが自称・魔界皇帝、キシリカ・キシリス。  21文字/2.76秒 = 7.6字/秒
    #         （0.56秒 足せば 6.3字/秒。読み上げの実測 6.46 とほぼ一致）
    #
    # 声の中にある切れ目は、どこへ行っても今より悪くはならない。
    # そこだけ本人の道具と同じ 0.12秒まで降ろす。
    # **合っている切れ目の候補は増やさない**（増やすと、過去3回失敗した
    #   「言葉の途中の息つぎに吸い寄せられる」が戻る）。
    ma_hiroi = sorted(max(a + 0.02, b - LEAD) for (a, b) in sils
                      if (b - a) >= YOBI_SAITAN[0])
    if not ma:
        return slots, 0, 0.0
    kugiri = [slots[0][0]] + [st + du for (st, du, _t) in slots]
    moji = [max(0.5, disp_len((tx or u"").strip())) for (_s, _d, tx) in slots]
    n = len(slots)
    ugoita, ichiban = 0, 0.0

    muon = sorted((a, b) for (a, b) in sils if b > a)

    def koe_jikan(st2, en2):
        u"""その区間のうち、**声が鳴っている時間**（koe_dake と同じ）。

        ■ ここを尺のままやって、1回外した（2026-10-22）

        字幕は「次の声が出る 0.12秒前」まで出すので、
        **尺には後ろの無音がまるごと入っている。**
        尺で釣り合いを見ると、「。」のあとの長い間を持つ字幕が
        「もらいすぎ」と出て、正しい所を動かしにいってしまう。
        （材料の A/B で1か所も良くならなかったのはこれが理由）
        無音を引いて、声の時間だけで比べる。
        """
        naka2 = max(0.0, en2 - st2)
        for (a1, b1) in muon:
            if b1 <= st2 or a1 >= en2:
                continue
            naka2 -= max(0.0, min(b1, en2) - max(a1, st2))
        return max(0.0, naka2)

    def son(hidari, migi, i):
        u"""切れ目 i を hidari〜migi に置いたときの、釣り合いの悪さ。"""
        d1 = koe_jikan(hidari, migi)
        d2 = koe_jikan(migi, kugiri[i + 1])
        if d1 <= 0.05 or d2 <= 0.05:
            return 1e9
        kei = moji[i - 1] + moji[i]
        zen = d1 + d2
        w1 = zen * moji[i - 1] / kei
        w2 = zen * moji[i] / kei
        return abs(d1 / w1 - 1.0) + abs(d2 / w2 - 1.0)

    for i in range(1, n):
        t = kugiri[i]
        if ikari_ka(t):
            continue                       # 段落の境目は動かさない
        ima = son(kugiri[i - 1], t, i)
        if ima >= 1e8:
            continue
        erabu, yosa = None, ima
        # 声の中に落ちている切れ目だけ、短い間も候補にする（上の注記）
        for saki in (ma_hiroi if koe_no_naka_ka(t, sils) else ma):
            if abs(saki - t) > mado or abs(saki - t) < 0.01:
                continue
            if not (kugiri[i - 1] + 0.12 < saki < kugiri[i + 1] - 0.12):
                continue
            if ikari_ka(saki):
                continue
            # **はっきり良くなるときだけ動かす。**
            # 僅差で動かすと、測るたびに行き先が変わる（さいころになる）。
            tsugi = son(kugiri[i - 1], saki, i)
            if tsugi < yosa - 0.08:
                erabu, yosa = saki, tsugi
        if erabu is None:
            continue
        ugoita += 1
        ichiban = max(ichiban, abs(erabu - t))
        kugiri[i] = erabu
    if not ugoita:
        return slots, 0, 0.0
    out = []
    for i, (_st, _du, tx) in enumerate(slots):
        out.append((kugiri[i], max(0.12, kugiri[i + 1] - kugiri[i]), tx))
    return out, ugoita, ichiban


def koe_dake(st, en, muon):
    u"""その区間のうち、声が鳴っている時間（無音を引いたもの）。"""
    naka = max(0.0, en - st)
    for (a, b) in muon:
        if b <= st or a >= en:
            continue
        naka -= max(0.0, min(b, en) - max(a, st))
    return max(0.0, naka)


def tsuriai_son(d1, d2, m1, m2):
    u"""2枚の声の時間が、文字数と釣り合っているか（0 が完全）。"""
    if d1 <= 0.05 or d2 <= 0.05 or m1 <= 0 or m2 <= 0:
        return 1e9
    zen = d1 + d2
    return abs(d1 / (zen * m1 / (m1 + m2)) - 1.0) \
        + abs(d2 / (zen * m2 / (m1 + m2)) - 1.0)


# 切り口を別の「、」へずらすのを切る旗（A/B 用）
TEN_ZURASHI = [os.environ.get(u"MS_TENZURASHI", u"1") != u"0"]


def ten_wo_zurasu(slots, sils, ue, mijika=0.0, mado=1.2):
    u"""声の途中に落ちた切れ目を、**別の「、」へずらす**（2026-10-22）

    ■ つなげない所に、まだ道が1本あった

    声の途中で切り替わる所は、これまで「くっつけて消す」しか手が無かった。
    くっつけるには2行に収まらないといけないので、本人の第6回では

        5:23  つなぐと 68文字 … 入らない
        3:09  つなぐと 69文字 … 入らない

    と出て、**台本を直してください**で終わっていた。

    けれど切る場所は「、」のどれでもよい。文を変えずに、
    **切り口だけ隣の「、」へずらせば**、本物の間に乗ることがある。

        いま   つまり二つ目の助言は、「路地裏を探せ」と言いながら、｜その実、…
        ずらす つまり二つ目の助言は、「路地裏を探せ」と言いながら、その実、｜…
                                                           27→31文字  42→38文字

    どちらも2行に収まり、**字幕の文字はひとつも変わらない。**
    声が本当に止まっている所に切れ目が乗るので、
    そのまま 間の右端へそろえれば、ずれは 0 になる。

    やるのは次を全部みたすときだけ:
      ・いまの切れ目が声の真ん中に落ちている（＝すでに壊れている）
      ・前の字幕が「。」で終わっていない（同じ文の中。文はまたがない）
      ・ずらした先に、本物の間がある（窓 %s秒）
      ・切った両方が2行に収まり、短すぎない

    前後の字幕の**始まりと終わりは動かさない**ので、
    まわりの時刻には一切さわらない。

    戻り値: (slots, ずらした数, いちばん大きくずらした秒数)
    """ % mado
    if len(slots) < 2 or not sils or not TEN_ZURASHI[0]:
        return slots, 0, 0.0
    ma = sorted((a, b) for (a, b) in sils if b > a)

    def migibata(a, b):
        return max(a + 0.02, b - LEAD)

    out = [list(x) for x in slots]
    zurashita, ichiban = 0, 0.0
    for i in range(1, len(out)):
        mae, ima = out[i - 1], out[i]
        t = ima[0]
        # koe_no_naka_ka は**真偽**を返す（深さではない）。数と比べない。
        if not koe_no_naka_ka(t, sils):
            continue                      # 声の中でないなら、さわらない
        if owari_bun(mae[2] or u""):
            continue                      # 文をまたぐ切れ目はずらさない
        hidari_moto, migi_moto = (mae[2] or u""), (ima[2] or u"")
        zen = hidari_moto + migi_moto
        if not zen.strip():
            continue
        a0, b0 = mae[0], ima[0] + ima[1]
        if b0 - a0 < 1.0:
            continue
        # 切れる所＝「、」「。」の直後。いまの所は除く。
        koho = [j for j in range(1, len(zen))
                if zen[j - 1] in u"、。！？" and j != len(hidari_moto)]
        if not koho:
            continue
        erabu = None
        for j in koho:
            hidari, migi = zen[:j], zen[j:]
            if disp_len(hidari) > ue or disp_len(migi) > ue:
                continue
            if mijika and (disp_len(hidari) < mijika or disp_len(migi) < mijika):
                continue
            # 見当は「声が出ている時間」で割る（間の長さに振り回されない）
            mitsu = mitsumori(a0, b0, [max(1, disp_len(hidari)),
                                       max(1, disp_len(migi))], sils)
            if not mitsu:
                continue
            me = mitsu[0]
            for (a, b) in ma:
                saki = migibata(a, b)
                if not (a0 + 0.25 < saki < b0 - 0.25):
                    continue
                if abs(saki - me) > mado or abs(saki - t) > mado:
                    continue
                if koe_no_naka_ka(saki, sils):
                    continue
                # ■ **見当との近さで選ぶのをやめた**（2026-10-22）
                #
                # はじめは「見当にいちばん近い間」を選んでいた。
                # 見当は文字数で割ったものなので ±25% ずれる。
                # そのため**別の「、」の間を掴み**、材料の最大ずれが
                # 1.15秒 → 1.80秒 に悪化した（乱数2）。
                #
                # 位置で選ばず、**声の時間が文字数と釣り合うか**で選ぶ。
                # 切った両方の「声だけの時間」を文字数の比と比べ、
                # 釣り合っているものだけを採る。釣り合わない間は
                # そもそも別の「、」の所なので、これで落ちる。
                d1 = koe_dake(a0, saki, ma)
                d2 = koe_dake(saki, b0, ma)
                son2 = tsuriai_son(d1, d2, disp_len(hidari), disp_len(migi))
                if son2 > 0.25:
                    continue
                if erabu is None or son2 < erabu[0]:
                    erabu = (son2, saki, hidari, migi)
        if erabu is None:
            continue
        _k, saki, hidari, migi = erabu
        if saki <= a0 + 0.12 or saki >= b0 - 0.12:
            continue
        zurashita += 1
        ichiban = max(ichiban, abs(saki - t))
        out[i - 1] = [a0, saki - a0, hidari]
        out[i] = [saki, b0 - saki, migi]
    if not zurashita:
        return slots, 0, 0.0
    return [tuple(x) for x in out], zurashita, ichiban


def ma_no_migibata(slots, sils, lead=None, ikari=None):
    u"""切れ目を、いま入っている「間」の**右端**へそろえる。

    ■ これが本人の「音ズレ」の正体だった（2026-10-21・6回目でやっと）

    本人の道具（ずれ実測.py）はこう測る。

        moto … その字幕の声が**出るはずの**時刻 ＝ 字幕の開始 ＋ LEAD
        c    … merged.wav で声が**実際に出た**時刻（無音の終わり）
        moto < c なら「字幕と絵が先に進む」

    つまり **切れ目は「間の終わり − LEAD」に無いと 0 にならない。**

    ところが見当（mitsumori → _to_real）は、文字の割合を
    「声が出ている時間」の上に乗せて実時間へ戻す作りで、
    割合がちょうど区間の端に来ると **`a + (x - base)` が
    その区間の終わり＝「間の始まり」**を返す。

        間 = (b, b+g) のとき
        置かれる所  b            ← 前の声が止まった瞬間
        正しい所    b + g - LEAD ← 次の声が出る直前
        ずれ        g - LEAD     ← **g がそのまま誤差になる**

    本人の第6回の数字が、これと一粒ずつ合う。

        平均 0.15秒    ← ふつうの「、」の息継ぎ 0.27秒 − 0.12
        0.40〜0.55秒   ← 「。」のあとの間 0.52〜0.67秒 − 0.12
        最大 0.80秒    ← 0.92秒の間
        **53枚のうち52枚が「先に進む」** ← 片側にしか出ない誤差

    片側にしか出ないずれは、置き場所の迷いではなく**ものさしのずれ**。
    6回「どの間に寄せるか」を直していたが、**間は最初から合っていて、
    その間のどちら端に置くかを間違えていた。**

    ■ だから、ここは錨も動かす（ただし同じ無音の中だけ）

    錨の役目は「あとの工程に**別の場所**へ引きずられないこと」。
    同じ無音の中で端から端へ寄せるのは、場所を変えていない。
    声をまたがないので、これまで3回失敗した「遠くの間に吸い寄せられる」
    壊れ方は原理的に起きない。またぐ動きはここでは一切しない。

    戻り値: (slots, 動かした数, いちばん大きく動かした秒数)
    """
    if len(slots) < 2 or not sils or not MIGIBATA[0]:
        return slots, 0, 0.0
    lead = LEAD if lead is None else lead
    # ■ **本人の道具に見えない「間」に乗せてはいけない**（2026-10-23）
    #
    # ここは `if b > a` で、無音を**長さで選んでいなかった。**
    # ところが sils は 0.04秒以上で拾ってあり（sils_k）、
    # 本人の ずれ実測.py は **-35dB / 0.12秒以上**しか拾わない。
    #
    # つまり 0.04〜0.11秒 の小さな間に右端をそろえると、
    #   こちら … 「右端にそろえた」（ずれ 0 のつもり）
    #   本人   … その間が見えないので、**その前の本物の声の始まり**と
    #            比べられて、間の手前ぜんぶがずれになる
    # と、**二つの物差しが別の所を指す。**
    #
    # 第6回に残った2か所がこれに合う。どちらも
    # 確認用/時刻の作り方_字幕ごと.txt では 位置=**声の中**（＝
    # koe_no_naka_ka は 0.12秒以上しか見ないので、小さい間は無いものとして
    # 数える）なのに、こちらは 170か所を「右端へそろえた」と言っていた。
    # 同じ表で **間の中 0枚** になっているのも、これで説明がつく。
    #
    #   4:44  居座る 0.50秒  「それが自称・魔界皇帝、キシリカ・キシリス。」
    #   3:09  居座る 0.51秒  「…ヒトガミの助言はすべて、」
    #
    # 物差しは本人のほうにそろえる。見えない間は候補から外す。
    ma = sorted((a, b) for (a, b) in sils if (b - a) >= YOBI_SAITAN[0])
    kugiri = [slots[0][0]] + [st + du for (st, du, _tx) in slots]
    n = len(kugiri)
    ugoita, ichiban = 0, 0.0
    for i in range(1, n - 1):
        t = kugiri[i]
        # ■ 探すのは「**声が出るはずの時刻**が入っている無音」（2026-10-22）
        #
        # はじめは `t`（字幕の開始）が無音に入っているかで探していた。
        # ところが本人の道具が見るのは `t + LEAD`（その字幕の声が
        # 出るはずの時刻）で、**別の所を見ていた。**
        #
        # 字幕の開始が無音の 0.1秒ほど手前（＝前の声の最後にわずかに
        # かかっている）とき、こちらは「無音に入っていない」として
        # 動かさず、道具は「無音に入っているが右端でない」と数える。
        # 本人の第6回で 0.45秒を超えて残った4か所のうち**3か所が
        # これ**だった（0:39 0.55秒 / 2:18 0.49秒 / 7:56 0.44秒）。
        #
        #   015  間の中 0.42秒 → ずれ 0.55秒
        #   046  間の中 0.37秒 → ずれ 0.49秒
        #   164  間の中 0.24秒 → ずれ 0.44秒
        #
        # 道具と同じ見方にする。前の声の端にわずかにかかっているぶんは
        # 右端へ寄せれば消える（動く幅はその無音の長さまでで止まる）。
        naka = None
        for (a, b) in ma:
            if a - 0.02 <= t + lead <= b + 0.02:
                naka = (a, b)
                break
        if naka is None:
            for (a, b) in ma:
                if a - 0.02 <= t <= b + 0.02:
                    naka = (a, b)
                    break
        if naka is None:
            continue
        a, b = naka
        saki = max(a + 0.02, b - lead)
        if saki <= t + 0.005:
            continue                      # もう右端にある
        # 順番は必ず守る。次の切れ目を越えない。
        saki = min(saki, kugiri[i + 1] - 0.12)
        if saki <= t + 0.005:
            continue
        ugoita += 1
        ichiban = max(ichiban, saki - t)
        kugiri[i] = saki
    if not ugoita:
        return slots, 0, 0.0
    out = []
    for i, (_st, _du, tx) in enumerate(slots):
        out.append((kugiri[i], max(0.12, kugiri[i + 1] - kugiri[i]), tx))
    return out, ugoita, ichiban


# ■ 「声の中に残った切れ目を、本物の間へ移す」── 5回目（2026-10-23）
#
# 同じ所を4回やって4回やめている。**今回どこが違うのかを先に書く。**
# ここを書かずに手を入れると、また同じ失敗に戻る。
#
#   (a) v153「直前に無音が終わった所へ戻す」
#       → いつも手前へ動かした。最大 2.62秒 まで悪化。
#   (b) koe_ni_awaseru「全部の切れ目を声の始まりへ合わせ直す」
#       → 正しく置けている切れ目まで動かした。
#   (c) ma_ni_warinaosu「2枚ぶんの本文を合わせて割り直す」
#       → 本文の切り方まで変えて、その先が崩れた。
#   (d) koe_no_naka_ugokasu（v159・UGOKASU_TSUKAU=False のまま）
#       → **いちばん近い間**へ動かした。窓が 2.00秒 もあり、
#         1.6秒 先の関係ない間へ飛んで 最大 0.92→1.66秒 に悪化。
#
# そして **wariai_awase（v166）は本人の回で1か所も動かなかった。**
# 理由は (d) の中にもう書いてあった ──
#
#   > はじめは「比例配分がいちばん良くなる間」を選ばせた。
#   > **1か所も動かなかった。**
#   >   前の字幕 20文字 / 3.10秒 ＝ 比 1.00  ← いま（声の中・誤り）
#   >   正しい所へ動かすと 2.26秒 ＝ 比 0.73  ← **下がる**
#
# **声の中にある切れ目は、釣り合いだけ見ると行儀よく見えることがある。**
# wariai_awase は「いまより釣り合いが良くなる所」しか選べないので、
# ここでは必ず空振りする。第6回の記録がそのとおりだった
# （「文字数との釣り合いで乗せ直しました」の行が1行も出ていない）。
#
# ■ だから今回の違いは1つだけ。**「いまより良いか」を聞かない。**
#
#   ① 触るのは、本人の物差しで**声の中**と出た切れ目だけ（(b) との違い）。
#   ② 候補は、本人の道具に**見える**間（0.12秒以上）の右端だけ。
#      見えない小さな間に乗せても、本人の画面では直らない。
#   ③ 選ぶのは**釣り合いがいちばん良い候補**。
#      ただし「いまより良くなること」は**求めない。**
#      声の中に落ちている切れ目は、釣り合いが何であろうと間違っている。
#      間違っていると分かっている所に残す理由は無い（(d) の
#      「近いほうを選ぶ」とも、wariai_awase の「良くなる所」とも違う）。
#   ④ 窓は 1.2秒（(d) の 2.00秒 ではない）。さらに前後の字幕が
#      文字数に見合う尺の SUKUU_YUKA 割を下回る候補は断る（歯止め）。
#   ⑤ 本文は1文字も動かさない（(c) との違い）。
#
# 本人の第6回で狙っているのはこの2か所。どちらも 位置=**声の中**で、
# となりとの釣り合いは「切れ目が早すぎる」と出ている。
#
#   3:09  居座る 0.51秒 ／ 釣り合い +0.64秒
#   4:44  居座る 0.50秒 ／ 釣り合い +0.56秒
#
# **2つの物差しが逆を指している。** ずれ実測は順番を守って声の始まりに
# 当てる作りなので、切れ目が2つの間のあいだに落ちると、近いほうの
# （＝手前の）始まりに当たって「居座る」と出る。向きはそちらでは決まらない。
# 向きを決められるのは釣り合いのほうだけなので、選ぶのは釣り合いでやる。
NAKA_SUKUU = [os.environ.get(u"MS_NAKASUKUU", u"1") != u"0"]
# 動かした先で、前後どちらの字幕も文字数に見合う尺の何割を保つか。
# **これは調整値ではなく歯止め。** 下回る候補は選ばない。
SUKUU_YUKA = [0.60]
# ■ **行き先の釣り合いが、それ自体よくないなら動かさない**（2026-10-23）
#
# 「いまより良いかを聞かない」だけにしたら、材料で1か所だけ
# **1.54秒まで悪化した。** 中身を見たらこうだった。
#
#   0:25 → 0:24  (-0.79秒)  釣り合い 0.283
#   動かす前  字幕 25.58 / 声 26.33  ＝ ずれ 0.75
#   動かした後 字幕 24.67 / 声 26.33  ＝ ずれ 1.54   ← **倍になった**
#
# つまり「今より良いか」を捨てたのは正しいが、
# **行き先そのものが釣り合っていない候補まで選んでしまった。**
# 材料の読む速さは切れはしごとに ±25% ばらつくので、
# 釣り合いが 0.3 もずれている候補は、ただの当てずっぽうになる。
#
# だから「いまとの比べ」ではなく「**その候補の釣り合いの絶対値**」で切る。
# 線は 0.25 ── ten_wo_zurasu が同じ理由で使っている線と同じにする。
# 15か所のうち 6か所がこれで落ちるが、落ちた側は動かないだけで
# 悪くはならない（声の中に残るので、台本側の知らせに出る）。
SUKUU_SON_UE = [0.25]
# 断った切れ目の中身。**7回外しているので、次は推測で直さない。**
# 残った所ごとに「前後の見える間までの秒数」と「その候補の釣り合い」を
# ログに出し、本人のログだけで原因が分かるようにする。
SUKUU_KOTOWARI = []
# ■ 「。」のあとの切れ目は、**いちばん長い間**へ（2026-11-16・本人の画面）
#
#   本人のラブコメ20選（v193）で、字幕が声とずれた2つの場面はどちらも「。」のあと:
#
#     1:31 「…兵器、ISを扱う学園。」→「そこへ世界中の男性の中で…」
#          近い間: 手前 -0.38秒（釣り合い 0.41）／ 先 無し      ← 動かせず、声の中に残った
#     9:39 「本作の魅力は、兄妹の距離の動き方。」→「隠していた側と…」
#          +1.50秒 先の間へ動かした                          ← 0.95秒 遅れて切り替わった
#
#   「。」では読み上げが必ず止まる（間が「、」よりずっと長い）。だから正しい行き先は
#   **すぐ手前（または先）にある長い間**で、そこは文字数との釣り合いでは選べない
#   （前の字幕が短いと「釣り合わない」と出て、歯止め 0.25 で弾かれる）。
#   「。」のあとだけ、歯止めの代わりに**間の長さ**で選ぶ。「、」のあとは今までどおり。
#   MS_KUTEN_MA=0 で前の動きに戻る（材料で比べるため）。
KUTEN_MA = [os.environ.get(u"MS_KUTEN_MA", u"1") != u"0"]
# 「。」の間とみなす長さ。**短い息継ぎは「。」の間ではない。**
#   最初は長さを見ずに「いちばん長い間」にしていて、ずれ検査のきつい材料（乱数3）で
#   0.13秒の息継ぎが2つしか無い所を選び、1.70 → 2.81秒 に悪化した
#   （本物の間は窓の外 +1.82秒。どちらも釣り合い 0.60〜0.69 の当てずっぽう）。
#   材料の「。」の間は 0.40〜0.55秒、息継ぎは 0.12〜0.18秒。あいだを取って 0.25秒。
#   これより短い間しか無い所は、「、」と同じ今までの選び方に戻る。
try:
    KUTEN_SAITAN = [float(os.environ.get(u"MS_KUTEN_SAITAN", u"0.25"))]
except Exception:
    KUTEN_SAITAN = [0.25]
# 窓。(d) の 2.00秒 では 1.6秒先の関係ない間へ飛んだ。ここは
# 「いちばん近い」ではなく「釣り合いがいちばん良い」で選ぶので、
# 遠くの関係ない間は釣り合いが悪く、選ばれない。A/B 用に env で動かせる。
try:
    SUKUU_MADO = [float(os.environ.get(u"MS_SUKUU_MADO", u"1.60"))]
except Exception:
    SUKUU_MADO = [1.60]


def koe_no_naka_sukuu(slots, sils, danraku, mado=None):
    u"""声の中に残った切れ目を、**見える**間の右端へ移す。

    上の注記に、4回やめた理由と今回の違いを全部書いてある。
    戻り値: (slots, 動かした数, いちばん大きく動かした秒数, [知らせ])
    """
    if len(slots) < 2 or not sils or not NAKA_SUKUU[0]:
        return slots, 0, 0.0, []
    mado = SUKUU_MADO[0] if mado is None else mado
    ik = sorted(danraku or [])

    def ikari_ka(t):
        return any(abs(t - x) <= 0.06 for x in ik)

    # 本人の道具が見るのと同じ間（-35dB / 0.12秒以上）だけを候補にする
    ma12 = [(a, b) for (a, b) in sils if (b - a) >= YOBI_SAITAN[0]]
    kouho = sorted(set(max(a + 0.02, b - LEAD) for (a, b) in ma12))
    if not kouho:
        return slots, 0, 0.0, []
    ma_naga = {}
    for (a, b) in ma12:
        c = max(a + 0.02, b - LEAD)
        ma_naga[c] = max(ma_naga.get(c, 0.0), b - a)
    muon = sorted((a, b) for (a, b) in sils if b > a)
    kugiri = [slots[0][0]] + [st + du for (st, du, _t) in slots]
    moji = [max(0.5, disp_len((tx or u"").strip())) for (_s, _d, tx) in slots]
    zen_koe = max(0.001, koe_dake(kugiri[0], kugiri[-1], muon))
    hayasa = (sum(moji) or 1.0) / zen_koe      # この動画の実際の字/秒（声だけ）

    def wari(q, a, b):
        u"""字幕 q が a〜b をもらったとき、文字数に見合う尺の何割か。"""
        hoshii = moji[q] / hayasa
        return koe_dake(a, b, muon) / hoshii if hoshii > 0.001 else 1.0

    ugoita, ichiban, shirase = 0, 0.0, []
    del SUKUU_KOTOWARI[:]
    for i in range(1, len(slots)):
        t = kugiri[i]
        if ikari_ka(t):
            continue                   # 段落の境目は測ったもの。動かさない
        if not koe_no_naka_ka(t, sils):
            continue                   # 間に乗っている所には触らない
        a0, b0 = kugiri[i - 1], kugiri[i + 1]
        erabu, mita = None, []
        kuten_ato = KUTEN_MA[0] and (slots[i - 1][2] or u"").strip().endswith(
            (u"。", u"！", u"？", u"!", u"?"))
        kuten_best = None
        for c in kouho:
            if abs(c - t) > mado or abs(c - t) < 0.01:
                continue
            if c <= a0 + 0.20 or c >= b0 - 0.20:
                continue
            if ikari_ka(c):
                continue               # 段落の境目は別の字幕のもの
            son2 = tsuriai_son(koe_dake(a0, c, muon), koe_dake(c, b0, muon),
                               moji[i - 1], moji[i])
            w1, w2 = wari(i - 1, a0, c), wari(i, c, b0)
            mita.append((c - t, son2 if son2 < 1e8 else None, min(w1, w2)))
            if min(w1, w2) < SUKUU_YUKA[0]:
                continue               # 歯止め。前後どちらかが短すぎになる
            if kuten_ato and ma_naga.get(c, 0.0) >= KUTEN_SAITAN[0]:
                # 「。」のあと：いちばん長い間、同じなら近いほう
                k2 = (-ma_naga.get(c, 0.0), abs(c - t))
                if kuten_best is None or k2 < kuten_best[0]:
                    kuten_best = (k2, c, son2 if son2 < 1e8 else 9.99)
            if son2 >= 1e8 or son2 > SUKUU_SON_UE[0]:
                continue      # 行き先そのものが釣り合っていない（上の注記）
            if erabu is None or son2 < erabu[0]:
                erabu = (son2, c)
        if kuten_best is not None:
            erabu = (kuten_best[2], kuten_best[1])
        if erabu is None:
            # **なぜ動かせなかったか**を残す（推測で直さないため）
            _m = [x for x in mita if x[0] < 0]
            _a = [x for x in mita if x[0] > 0]
            mae = max(_m, key=lambda x: x[0]) if _m else None
            ato = min(_a, key=lambda x: x[0]) if _a else None
            SUKUU_KOTOWARI.append((t, (slots[i - 1][2] or u"").strip(),
                                   mae, ato, len(mita)))
            continue
        saki = erabu[1]
        ugoita += 1
        ichiban = max(ichiban, abs(saki - t))
        shirase.append((t, saki, (slots[i - 1][2] or u"").strip(),
                        erabu[0]))
        kugiri[i] = saki
    if not ugoita:
        return slots, 0, 0.0, []
    for i in range(1, len(kugiri)):
        if kugiri[i] <= kugiri[i - 1] + 0.12:
            kugiri[i] = kugiri[i - 1] + 0.12
    out = [(kugiri[i], max(0.12, kugiri[i + 1] - kugiri[i]), slots[i][2])
           for i in range(len(slots))]
    return out, ugoita, ichiban, shirase


def place_in_chunk(sents_idx, sents, a0, b0, sils, tol=2.4, saitan=None,
                   wariai=None):
    u"""かたまりの中で、文の切れ目を実際の「間」に置く。

    ■ 「ちょうど k-1 個あったら確定」をやめた（2026-10-06・本人のずれの原因）

    前は、この中の無音を長さで絞っていって **ちょうど k-1 個** になったら、
    位置をまったく見ずにそれを文の切れ目と決めていた（「推測ゼロ」と称して）。

    作った材料で実測した例（段落24・9かたまり）
        本当の文の切れ目        418.45 / 427.90
        文字数で割った目安      418.07 / 426.88  ← もともと十分近い
        「ちょうど2個」で確定   415.14 / 418.33  ← **9.6秒 早い**

    0.32秒以上の間がたまたま2つあっただけで、1つは「、」の息継ぎだった。
    **数が合うことは、位置が合っている証拠にならない。**
    しかもここで決まった切れ目は錨として固定されるので、あとで直せない。
    その段落だけ字幕・絵・声がずれ、次の段落の頭で戻る。
    本人が何度も言っていた「その区間だけずれる」はこれ。

    いまは koma_awase と**同じ道具**（ma_ni_yoseru）で寄せる。
    遠すぎる寄せは採らず、寄せられなかった所は寄せた所から割り直す。
    """
    k = len(sents_idx)
    if k == 1:
        return [(a0, b0)]
    ws = [max(1, len(sents[j])) for j in sents_idx]
    if wariai and len(wariai) == k:
        # **1行ずつの音声で実際に測った長さ**の割合が渡ってきた。
        # 文字数で割る当てずっぽうより、こちらがずっと確か。
        exp, cum = [], 0.0
        for q in range(k - 1):
            cum += wariai[q]
            exp.append(a0 + (b0 - a0) * cum)
    else:
        # 見当は「声が出ている時間」で割る（間の長さに振り回されないため）
        exp = mitsumori(a0, b0, ws, sils)
    # かたまりの末尾にある無音(=次のかたまりとの境目)は候補に入れない。
    # 「間の終わりの少し手前」＝次の声が出る直前に置く。
    naka = [(max(x + 0.02, y - LEAD), y - x) for (x, y) in (sils or [])
            if (y - x) >= (saitan if saitan is not None else KOUHO_SAITAN[0])
            and x > a0 + 0.05 and y < b0 - 0.05]
    naka.sort()
    # 文の切れ目なので、ぜんぶ「。」の切れ目
    got = ma_ni_yoseru(exp, naka, a0, b0, ws, tol=tol,
                       kuten=[True] * len(exp))
    bounds = [a0] + list(got) + [b0]
    for t in range(1, len(bounds)):
        if bounds[t] <= bounds[t - 1]:
            bounds[t] = min(b0, bounds[t - 1] + 0.30)
    return [(bounds[t], bounds[t + 1]) for t in range(k)]


def check_script_vs_srt(script, srt_path, names):
    """台本・音声・subtitle.srt が同じものから作られているか確かめる。

    台本を直したあとに音声を録り直さないと、字幕の中身は新しいのに
    区切りの位置が古いまま、ということが起きる。見た目には
    「字幕が音声とずれている」としか分からないので、ここで名指しする。
    """
    if not os.path.exists(srt_path):
        return
    chunks = srt_texts(srt_path)
    paras = [x.strip() for x in script.replace(u"\r\n", u"\n").split(u"\n") if x.strip()]
    if names and len(chunks) != len(names):
        say(u"")
        say(u"⚠ subtitle.srt の区切り %d個 と、音声ファイル %d個 が合いません。"
            % (len(chunks), len(names)))
        say(u"   台本を直したあと、音声を作り直していない可能性があります。")
        say(u"")
        return
    # 本文がどれだけ違うか
    a = _norm(u"".join(paras))
    b = _norm(u"".join(chunks))
    if a == b:
        return
    # ■ 句読点だけの違いは、台本が変わったのではない（2026-11-11・本人のログ）
    #
    #     台本  … 続く作品は、とらドラ！、制作はJ.C.スタッフ。
    #     音声側… 続く作品は、とらドラ！制作はJ.C.スタッフ。
    #
    # subtitle.srt を作る側が「！」のあとの「、」を落とす。20選は
    # 「とらドラ！、制作は…」と題名のすぐあとに「、」が来るので必ず当たり、
    # **録り直したばかりの音声に「1 で音声を作り直してください」と出ていた。**
    # 言葉が同じなら黙る。違うのが言葉のときだけ知らせる。
    if _norm_k(a) == _norm_k(b):
        return
    # どこから違うか
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    say(u"")
    say(u"⚠ 台本と subtitle.srt の本文が違います。")
    say(u"   同じなのは先頭から %d文字まで。そこから先が食い違っています。" % i)
    say(u"     台本  … %s" % a[max(0, i - 12):i + 28])
    say(u"     音声側… %s" % b[max(0, i - 12):i + 28])
    say(u"   台本を直したなら、メニューの 1 で音声を作り直してください。")
    say(u"   そうしないと、字幕と絵の切り替わりが音声とずれます。")
    say(u"")


def koe_no_katamari(sils, total, atama=0.0):
    u"""無音の並びから「声のかたまり」の並びを作る。(開始, 終了) の並び。"""
    out, t = [], atama
    for (a, b) in sorted(sils or []):
        if a > t + 0.01:
            out.append((t, a))
        t = max(t, b)
    if total > t + 0.01:
        out.append((t, total))
    return out


# 突き合わせが使えたかどうかを、あとで報告するために覚えておく。
TSUKIAWASE = [u""]
# 段落ごとの (1行ずつの音声の声のかたまり, merged.wav の同じかたまり)。
# kugiri_tsukiawase が数と長さを確かめて1対1に対応づけたものだけ入る（2026-11-18）。
TSUKI_KATAMARI = []


def kugiri_tsukiawase(folder, names, total, sils, noise_db=-35):
    u"""段落の境目を**測る**。寄せない。見当も使わない。（2026-10-19）

    ■ やり方を一から考え直した（本人の指定）

    > また同じところでずれています。一度やり方を一から考え直し、
    > しっかりあなたの方でずれがないのか検証したうえで出力してください

    これまでは「文字数から見当をつけて、近くの無音に寄せる」だった。
    寄せ先の選び方を7回直して、7回とも同じ所が残った。
    **寄せるという形そのものが間違っていた。** 当てに行くのをやめる。

    ■ 気づいたこと ── 答えは最初から手元にあった

    merged.wav は 1行ずつの音声をつないだもので、
    つなぎ目の**無音だけ**を削る。**声そのものは1サンプルも変えていない。**

    だから「声のかたまり」の並びは、1行ずつの音声を順に並べたものと
    **同じ数・同じ長さで並ぶ。** 削られるのは、かたまりの外側だけ。

        ① merged.wav の声のかたまりを順に並べる
        ② 1行ずつの音声それぞれの、中のかたまりの数を数える
        ③ その数の順に割り当てる
           → その行の最初のかたまりの頭が、その段落の始まり

    推測が1つも入らない。寄せ幅も窓も要らない。

    ■ 自分で検証する

    使う前に2つ確かめる。どちらかが合わなければ **None を返して
    今までの道に戻す。** 測れていないのに測った顔をするほうが害が大きい。

        ・かたまりの数が、1行ずつの合計と merged.wav で一致するか
        ・対応づけたかたまりの**長さ**が 0.06秒 以内で一致するか

    戻り値 (境目の並び, 説明) / 使えないときは (None, 理由)
    """
    del TSUKI_KATAMARI[:]
    oya = koe_no_katamari(sils, total)
    if not oya:
        return None, u"merged.wav に声のかたまりが見つかりません"
    ko = []
    for n in names:
        p = os.path.join(folder, n)
        d = audio_duration(p) or 0.0
        if d <= 0:
            return None, u"%s の長さが読めません" % n
        r = koe_no_katamari(detect_silences(p, noise_db, 0.05), d)
        if not r:
            return None, u"%s に声のかたまりがありません" % n
        ko.append(r)
    kei = sum(len(r) for r in ko)
    if kei != len(oya):
        return None, (u"声のかたまりの数が合いません"
                      u"（1行ずつの合計 %d / merged.wav %d）" % (kei, len(oya)))

    out, i, warui = [], 0, []
    for gi, r in enumerate(ko):
        hajime = oya[i][0]
        if gi == 0:
            out.append(0.0)
        else:
            # 境目は「声が出る LEAD 秒前」。kugiri_awase と同じ置き方。
            out.append(max(out[-1] + 0.05, min(hajime - LEAD, total - 0.05)))
        for (a2, b2) in r:
            if abs((oya[i][1] - oya[i][0]) - (b2 - a2)) > 0.06:
                warui.append((gi + 1, b2 - a2, oya[i][1] - oya[i][0]))
            i += 1
    out.append(total)
    if warui:
        return None, (u"声のかたまりの長さが合いません（%d か所。はじめは %d行目で "
                      u"1行ずつ %.2f秒 / merged.wav %.2f秒）"
                      % (len(warui), warui[0][0], warui[0][1], warui[0][2]))
    i = 0
    for r in ko:
        TSUKI_KATAMARI.append((list(r), list(oya[i:i + len(r)])))
        i += len(r)
    return out, (u"段落の境目を merged.wav と突き合わせて**測りました**"
                 u"（声のかたまり %d個が1つずつ対応。推測も寄せもゼロ）" % kei)


def kugiri_awase(durs, total, sils, mado=1.5, saitan=0.20):
    u"""1行ずつの音声の境目を、merged.wav の本物の無音に合わせ直す。

    ■ なぜ要るか（本人の画面で、冒頭だけ字幕と声がずれた）

    merged.wav は 1行ずつの音声をつなぐときに、行の前後の無音を削るので、
    合計が縮む（実測 540.81秒 → 534.44秒）。
    この縮みは**行の長さに比例しない。**
    後ろに長い間がある行はたくさん縮み、間の無い行はほとんど縮まない。

    前は一律 0.9882倍にしていたので、
      ・削られた量が平均より多い行のあとは、字幕が**遅れる**
      ・平均より少ない行のあとは、字幕が**早まる**
    しかも合計は必ず合うので、**最後だけは合い、途中でずれる。**
    本人の「冒頭からヒトガミの目的の章までずれる」はこれ。

    ■ どう直すか

    行の境目は、merged.wav の中では必ず無音の中にある（そこを削ったので）。
    一律倍率で出した目安の近くにある無音の**まん中**へ寄せる。
    寄せ先が無ければ目安のまま。順番が入れ替わらないようにだけ見る。

    戻り値: 境目の時刻の並び（0 と total を含む len(durs)+1 個）
    """
    n = len(durs)
    if n < 2:
        return [0.0, total]
    # **長さで絞るのが肝心。**
    # 本物の声は、子音や息つぎで言葉の途中でも 0.03〜0.12秒 切れる。
    # 長さを見ずに拾うと、段落の境目がその途切れに吸い寄せられ、
    # その段落まるごと 1.5〜2.2秒 ずれる（実測）。
    # 段落の境目は、必ず 0.2秒 以上の本物の間の中にある。
    # ■ 「間のまん中」ではなく「間の終わりの少し手前」に置く（2026-10-05）
    #
    # まん中に置いていたので、**段落の境目がいつも 0.36秒 早かった。**
    # つなぎ目の間は 0.5秒ほどあるので、まん中＝声が出る 0.25秒前。
    # そこに LEAD(0.12秒) がさらに乗って 0.36秒。実測でぴたりと出た
    # （最大0.38 / 平均0.36 / ほぼ全部が 0.3秒超）。
    # 声が出る直前に置けば、その 0.36秒 はまるごと消える。
    #
    # 長さで絞るのも肝心。本物の声は子音や息つぎで言葉の途中でも
    # 0.02〜0.09秒 切れるので、長さを見ないと境目がそちらへ吸い寄せられる。
    naka = sorted(max(a + 0.02, b - LEAD) for (a, b) in (sils or [])
                  if b - a >= (saitan if saitan is not None
                               else KOUHO_SAITAN[0]))

    # 合わせるたびに「残りの本物の時間 ÷ 残りの読み上げ時間」を計算し直す。
    #
    # 一度ずれたまま次を見積もると、ずれが積み上がって窓から外れ、
    # そこから先が全部合わなくなる（実際そうなった）。
    # 合わせ直した位置から測り直せば、ずれは次に持ち越さない。
    # ■ 寄せ先が無かった境目は、**短い無音にも降りて探す**（2026-10-18）
    #
    # 本人の指摘のひとつがここだった。
    #
    #   > 「キシリカ・キリシス」の部分で次の字幕と画像に移動
    #
    # 098「それが自称・魔界皇帝、キシリカ・キシリス。」は**段落の境目**で、
    # ログもこう出していた ── 「段落の境目なので動かせません」。
    #
    # 段落の境目は錨になり、あとの工程（寄せ・消し）が一切手を出せない。
    # **つまり、ここが外れたら誰も直せない。** 直せるのはこの関数だけ。
    #
    # 外れる筋はひとつしかない。候補（0.20秒以上の無音）が窓の中に
    # 1つも無く、`mezasu`（文字数から出した見当）のまま置かれたとき。
    # merged.wav はつなぎ目の無音を削るので、**削られて 0.20秒を下回った
    # つなぎ目**では、候補が消える。そうなると見当のままになり、
    # 比例配分でも「声の中」でもない、**ただの当てずっぽう**が錨になる。
    #
    # なので、見つからなかったときだけ 0.12秒まで降りて探す。
    # **これは「寄せ先を広げる」のではなく「寄せ先ゼロを埋める」直し。**
    # 0.20秒の候補があるときの振る舞いは1つも変えない（下の naka が先）。
    # 動かす先が無いものを見当のまま残すより、短くても本物の無音に
    # 乗せたほうがよい ── 段落の境目は、必ず無音の中にあるのだから。
    yobi = sorted(max(a + 0.02, b - LEAD) for (a, b) in (sils or [])
                  if YOBI_SAITAN[0] <= b - a < (saitan if saitan is not None
                                                else KOUHO_SAITAN[0]))
    out, t = [0.0], 0.0
    nokezu, sukui = 0, 0
    del KUGIRI_LOG[:]
    for k in range(1, n):
        nokori_honto = total - t
        nokori_yomi = float(sum(durs[k - 1:])) or 1.0
        mezasu = t + durs[k - 1] * (nokori_honto / nokori_yomi)
        chikai = [(abs(c - mezasu), c) for c in naka
                  if abs(c - mezasu) <= mado and c > t + 0.05]
        shurui = u"0.20秒の無音"
        if chikai:
            saki = min(chikai)[1]
        else:
            # 本物の寄せ先が無い。短い無音に降りる。それも無ければ見当のまま。
            # **窓は mado ではなく YOBI_MADO。** 上の節を読むこと。
            yo = [(abs(c - mezasu), c) for c in yobi
                  if abs(c - mezasu) <= min(mado, YOBI_MADO[0])
                  and c > t + 0.05]
            if yo:
                saki = min(yo)[1]
                sukui += 1
                shurui = u"短い無音(%.2f秒まで降りた)" % YOBI_SAITAN[0]
            else:
                saki = mezasu
                nokezu += 1
                shurui = u"**寄せ先なし・文字数の見当のまま**"
        saki = min(max(saki, t + 0.05), total - 0.05)
        KUGIRI_LOG.append((k, mezasu, saki, shurui))
        out.append(saki)
        t = saki
    out.append(total)
    # 動かした量が大きい境目を出す。**錨は誰も直せない**ので、
    # 外れていたらここに出ているものが疑わしい。
    ookii = sorted(KUGIRI_LOG, key=lambda x: -abs(x[2] - x[1]))
    miseru = [x for x in ookii if abs(x[2] - x[1]) >= 0.20][:8]
    if miseru:
        say(u"段落の境目で、文字数の見当から 0.20秒以上動かした所 %d か所:"
            % len([x for x in ookii if abs(x[2] - x[1]) >= 0.20]))
        for (k2, mez, sak, shu) in miseru:
            say(u"    %d:%02d  見当 %.2f秒 → 置いた %.2f秒 (%+.2f秒)  %s"
                % (int(sak) // 60, int(sak) % 60, mez, sak, sak - mez, shu))
        say(u"    ここが外れていたら、あとの工程では直せません（錨）。"
            u"この行をチャットに貼ってください。")
    if sukui or nokezu:
        say(u"段落の境目: 短い無音(%.2f秒/±%.2f秒)で拾い直した %d か所 / "
            u"寄せ先が無く見当のままの %d か所"
            u"%s" % (YOBI_SAITAN[0], YOBI_MADO[0], sukui, nokezu,
                     u"（この %d か所は錨になるので、あとで直せません）" % nokezu
                     if nokezu else u""))
    return out


# 1行ずつの音声から分かった「段落の境目」。**ここだけが実測。**
# その中の文の切れ目は見当なので、錨にしてはいけない（2026-10-06）。
JIKKOKU_KUGIRI = []

# ■ 段落ごとに「時刻をどう作ったか」を覚える（2026-10-20）
#
# 本人の「同じところでずれる」を3回読みちがえた。
# ログは錨のことを「段落の境目」と呼んでいて、
# 正解と突き合わせたら段落の境目は 0.001秒 で合っていた。
# **どの仕組みが置いた切れ目なのかが、どこにも出ていなかった。**
#
# 段落ごとに (境目の作り方, 中の切れ方) を残して 確認用 に書き出す。
# 本人がそれを貼れば、悪い所がどの仕組みのせいか**一目で決まる。**
# 推測で直す所を選ぶのを、これで終わりにする。
DANRAKU_TSUKURIKATA = []


def timeline_from_parts_srt(script, folder, names, srt_path, total, sils,
                            strict=False, noise_db=-35):
    """★ 1行ずつの音声の長さ + subtitle.srt の本文 から、正確な時刻表を作る。

    ・どこで区切れているか  → subtitle.srt の本文(これは正しい)
    ・各かたまりの長さ      → output フォルダの wav の実測(これも正しい)
    subtitle.srt の「時刻」だけが当てにならないので、そこだけ使わない。
    """
    if not os.path.exists(srt_path):
        return None, u"subtitle.srt がありません"
    chunks = srt_texts(srt_path)
    if len(chunks) != len(names):
        return None, u"音声 %d個 と subtitle.srt の %d個が合いません" % (len(names), len(chunks))
    paras = [p.strip() for p in script.replace(u"\r\n", u"\n").split(u"\n") if p.strip()]
    sents = []
    for p in paras:
        sents.extend(split_sentences(p))
    groups = group_sentences(sents, chunks)
    loose = u""
    if groups is None:
        if strict:
            # 推測で振り分ける前に、subtitle.srt を使わない正確な方法を試す。
            # 先に推測してしまうと、ズレたまま最後まで通ってしまう。
            return None, u"subtitle.srt の本文が台本と一致しません"
        # 本文が完全一致しなくても、区切りの数は正しいので使う。
        # 文を「文字数の比」でかたまりに割り振る。
        loose = u" (本文が完全一致しないため、文字数で振り分け)"
        clen = [max(1, len(_norm(c))) for c in chunks]
        tot = float(sum(clen))
        slen = [max(1, len(_norm(x))) for x in sents]
        stot = float(sum(slen))
        groups, i, acc = [], 0, 0.0
        for gi in range(len(chunks)):
            target = sum(clen[:gi + 1]) / tot
            took = []
            while i < len(sents) and (gi == len(chunks) - 1 or
                                      (acc + slen[i] / stot / 2.0) <= target):
                acc += slen[i] / stot
                took.append(i)
                i += 1
            if not took and i < len(sents):
                took = [i]
                acc += slen[i] / stot
                i += 1
            groups.append(took)
        while i < len(sents):
            groups[-1].append(i)
            i += 1
        if any(not g for g in groups):
            return None, u"台本の文と subtitle.srt の本文が対応づけられません"

    durs = [audio_duration(os.path.join(folder, n)) or 0.0 for n in names]
    ssum = sum(durs)
    if ssum <= 0:
        return None, u"音声の長さが読めません"
    scale = total / ssum
    head = (u"1行ずつの音声 %d個 (%s) の実測 %.2f秒 → merged.wav %.2f秒 (%.4f倍) / 文 %d"
            % (len(names), os.path.basename(folder) or u".", ssum, total, scale, len(sents)))

    # 行の境目は、一律倍率ではなく merged.wav の本物の無音に合わせる。
    # 一律だと、削られた無音の量が行ごとにちがうぶんだけ途中でずれる。
    # **まず測る。** 測れたらそれを使う（寄せない）。
    kugiri, tsuki = kugiri_tsukiawase(folder, names, total, sils, noise_db)
    TSUKIAWASE[0] = tsuki
    if kugiri:
        head += u" / " + tsuki
    else:
        head += u" / 突き合わせは使えませんでした(%s)。寄せに戻ります" % tsuki
        kugiri = kugiri_awase(durs, total, sils)
    zure = max(abs(kugiri[k] - sum(durs[:k]) * scale) for k in range(len(kugiri))) \
        if len(kugiri) > 1 else 0.0
    if zure > 0.15:
        head += u" / 境目を無音に合わせ直しました(最大 %.2f秒ぶん)" % zure

    out = [None] * len(sents)
    jissoku = 0
    del DANRAKU_TSUKURIKATA[:]
    sakikata = u"突き合わせ(測った)" if tsuki and kugiri else u"寄せ(見当→無音)"
    for gi, took in enumerate(groups):
        a0, b0 = kugiri[gi], kugiri[gi + 1]
        # ■ その段落の 1行ぶんの音声から、文の長さを**実際に測る**
        #
        # 文字数で割る当てずっぽうは、読む速さのばらつき（±25%）ぶん外れる。
        # 長い段落では 1.5〜2秒になり、そこへ「近くの間に寄せる」をかけるので
        # 1つ隣の間に吸い寄せられ、その段落がまるごとずれていた。
        #
        # 1行ずつの音声は削られていないので、その中の「間」は
        # 台本の「、」「。」とそのまま対応する。数が合ったときだけ使い、
        # 合わなければ今までどおり文字数で割る。
        wariai = None
        try:
            koma, moji = [], []
            for j in took:
                ps = kugiri_moji(sents[j])
                koma.append(len(ps))
                moji.extend(max(1, disp_len(x)) for x in ps)
            w2 = jissoku_wariai(os.path.join(folder, names[gi]), moji)
            iki2 = None
            if w2:
                w2, iki2 = w2
                wariai, t2 = [], 0
                for (j, n2) in zip(took, koma):
                    bun = w2[t2:t2 + n2]
                    wariai.append(sum(bun))
                    # 文の中の「、」の割り方も、測った長さで決める。
                    #
                    # ■ 切れはしが1つの文も必ず記録する（2026-10-07）
                    #
                    # 前は n2 > 1（「、」で2つ以上に割れる文）だけ記録していた。
                    # 引くほうは「その字幕の切れはしが**全部**そろっているか」で
                    # 判定するので、**1つでも記録が無い文が混ざると、
                    # その字幕まるごと文字数で割る**ほうへ落ちていた。
                    # そのせいで、測った長さを入れても数字が1つも動かなかった。
                    ik = iki2[t2:t2 + n2] if iki2 else [True] * n2
                    for (ko, wa3, k3) in zip(kugiri_moji(sents[j]), bun, ik):
                        JISSOKU_KOMA.append((ko, wa3, k3))
                    t2 += n2
                jissoku += 1
        except Exception:
            wariai = None
        DANRAKU_TSUKURIKATA.append(
            (gi + 1, a0, b0, sakikata,
             u"実測で割った" if wariai else u"**文字数で割った**",
             (sents[took[0]] if took else u"")[:40]))
        for (idx, (s2, e2)) in zip(took, place_in_chunk(took, sents, a0, b0, sils,
                                                        wariai=wariai)):
            out[idx] = (max(0.0, s2 - LEAD), e2, sents[idx])
    for j in range(len(out)):
        if out[j] is None:
            return None, u"割り当てに穴があります"
    # ■ 本当に実測から来た切れ目は、**段落の境目(kugiri)だけ**。
    #   その中の文の切れ目は place_in_chunk の見当であって、実測ではない。
    #   ここを呼び出し元に渡して、錨にするのは kugiri だけにする。
    JIKKOKU_KUGIRI[:] = [max(0.0, t - LEAD) for t in kugiri]
    if jissoku:
        head += (u" / %d/%d の段落は、1行ずつの音声で文の長さを実測しました"
                 % (jissoku, len(groups)))
    return out, head + (u" → 推測なしで対応しました。" if not loose else loose)


def timeline_from_parts(script, folder, names, total, speech_script=None):
    """1行ずつの音声の長さを足して、そのまま時刻表にする(推測ゼロ)。"""
    paras = [p.strip() for p in script.replace(u"\r\n", u"\n").split(u"\n") if p.strip()]
    sents = []
    for p in paras:
        sents.extend(split_sentences(p))
    durs = []
    for n in names:
        d = audio_duration(os.path.join(folder, n))
        durs.append(d if d else 0.0)
    m, n_s, n_p = len(durs), len(sents), len(paras)
    head = u"1行ずつの音声 %d個 (%s) / 文 %d / 段落 %d" % (m, os.path.basename(folder) or u"同じフォルダ", n_s, n_p)

    if m == n_s:
        units, ws = sents, None
    elif m == n_p:
        units, ws = paras, None
    else:
        return None, head + u" → 数が合わないので使えません"

    bounds, t = [], 0.0
    for d in durs:
        bounds.append((t, t + d))
        t += d
    scale = (total / t) if (t > 0 and abs(t - total) > 0.05) else 1.0
    if scale != 1.0:
        bounds = [(a * scale, b * scale) for (a, b) in bounds]
        head += u" (合計 %.2f秒 を merged.wav の %.2f秒 に合わせて %.4f倍)" % (t, total, scale)

    out = []
    if m == n_s:
        for j, (a, b) in enumerate(bounds):
            out.append((max(0.0, a - LEAD), b, sents[j]))
        return out, head + u" → 文と1対1。推測ゼロで対応しました。"
    # 段落単位 → 中の文は文字数で割る(段落の頭と尻は正確)
    for j, (a, b) in enumerate(bounds):
        ss = split_sentences(paras[j])
        for (s2, e2, tx) in split_text_by_time(paras[j], a, b, ss):
            out.append((max(0.0, s2 - LEAD), e2, tx))
    return out, head + u" → 段落と1対1。段落の境目は正確、中の文は文字数で配分。"


def timeline_from_audio(script, sils, total, speech_script=None):
    """台本と音声だけから時刻表を組み立てる。"""
    paras = [p.strip() for p in script.replace(u"\r\n", u"\n").split(u"\n") if p.strip()]
    sents = []
    for p in paras:
        sents.extend(split_sentences(p))
    if not sents:
        return [], u"台本から文を取り出せませんでした。"

    spoken_sents = sents
    if speech_script:
        sp = []
        for p in [q.strip() for q in speech_script.replace(u"\r\n", u"\n").split(u"\n") if q.strip()]:
            sp.extend(split_sentences(p))
        if len(sp) == len(sents):
            spoken_sents = sp
        else:
            say(u"  (読み上げ用の文数 %d が字幕用 %d と違うため、字幕用で見積もります)"
                % (len(sp), len(sents)))
    weights = [max(1, len(x)) for x in spoken_sents]
    frags = [_frags(x) for x in spoken_sents]
    n_sent, n_frag = len(sents), sum(frags)

    L, runs, kind, score = choose_granularity(sils, total, n_sent, n_frag)
    if not runs:
        return [], u"音声に「間」が見つかりませんでした。"
    m = len(runs)
    head = u"文 %d / 読点区切り %d / 見つけた発話区間 %d (無音%.2f秒以上)" % (
        n_sent, n_frag, m, L)

    # --- ぴったり合った場合は、推測なしで対応づける ---
    if kind == "sent" and m == n_sent:
        span = [[runs[j][0], runs[j][1]] for j in range(n_sent)]
        note = head + u" → 文の数と一致。推測なしで対応しました。"
    elif kind == "frag" and m == n_frag:
        span, k = [], 0
        for j in range(n_sent):
            a0 = runs[k][0]
            k += frags[j]
            span.append([a0, runs[k - 1][1]])
        note = head + u" → 読点区切りの数と一致。推測なしで対応しました。"
    else:
        groups = align_runs_to_sentences(runs, weights, frags if kind == "frag" else None)
        if not groups:
            return [], head + u" ・割り当てに失敗しました"
        span = times_from_groups(runs, groups, weights, total)
        one = sum(1 for g in groups if g[1] - g[0] == 1 and g[3] - g[2] == 1)
        note = head + u" → 数が %d ずれているため、長さで照合しました (%d組 / うち1対1 %d組)" % (
            score, len(groups), one)
        return [(span[j][0], span[j][1], sents[j]) for j in range(n_sent)], note

    # 声の少し前から出す / 隙間は前の文に足す
    out = []
    for t in range(n_sent):
        s2 = max(0.0, span[t][0] - LEAD)
        if out and s2 < out[-1][0] + 0.30:
            s2 = out[-1][0] + 0.30
        out.append([s2, span[t][1]])
    for t in range(n_sent - 1):
        out[t][1] = max(out[t][0] + 0.30, out[t + 1][0])
    out[-1][1] = max(out[-1][0] + 0.30, total)
    return [(out[j][0], out[j][1], sents[j]) for j in range(n_sent)], note


def _speech_pos(spans, frac, totspeech):
    """発話時間の frac 地点が、実時間でどこかを返す。"""
    want = frac * totspeech
    acc = 0.0
    for (a, b, d) in spans:
        if acc + d >= want:
            return a + (want - acc)
        acc += d
    return spans[-1][1] if spans else 0.0


def snap_to_silence(cues, sils, tol, total=0.0):
    """文の切れ目を、実際の音声の「間」に合わせ直す。

    make_srt.py の時刻が見積もりでも、無音の位置は音声そのものなので、
    ここに合わせれば発話とズレない。2回繰り返して収束させる。
    """
    if not cues or len(cues) < 2 or not sils:
        return cues, 0, 0.0
    centers = [(x + y) / 2.0 for (x, y) in sils]
    bounds = [cues[i][1] for i in range(len(cues) - 1)]
    lengths = [max(1, len(cues[i][2])) for i in range(len(cues))]
    orig = list(bounds)
    hit = 0
    for _ in range(2):
        bounds, hit = _snap_pass(bounds, centers, tol, lengths, total)
    moved = sum(1 for i in range(len(bounds)) if abs(bounds[i] - orig[i]) > 0.02)
    worst = max([abs(bounds[i] - orig[i]) for i in range(len(bounds))] or [0.0])
    out = []
    for i, (st, en, tx) in enumerate(cues):
        s2 = bounds[i - 1] if i > 0 else 0.0
        e2 = bounds[i] if i < len(bounds) else en
        out.append((s2, max(e2, s2 + 0.30), tx))
    return out, moved, worst


def rescale_cues(cues, total):
    """SRTの終わりと音声の長さが違うとき、全体を伸縮してズレを消す。

    make_srt.py が文字数から時刻を見積もっている場合、後ろへ行くほど
    実際の発話とズレる。最後を音声の長さに合わせて線形に直す。
    """
    if not cues or total <= 0:
        return cues, 1.0
    last = cues[-1][1]
    if last <= 0:
        return cues, 1.0
    k = total / last
    if abs(last - total) < 0.25:
        return cues, 1.0
    return [(st * k, en * k, tx) for (st, en, tx) in cues], k


def refine_cues(cues, max_sec, max_chars):
    """段落まるごとのキューを、文 → 読点 の順にほぐす。

    VOICEPEAKは一定の速さで読むので、文字数の比で時間を割り振れば
    実際の発話とほぼ合う。"""
    out = []
    hk = jissoku_hikidashi()
    for (st, en, tx) in cues:
        tx = u" ".join(tx.split())
        if not tx:
            continue
        if (en - st) <= max_sec and len(tx) <= max_chars:
            out.append((st, en, tx))
            continue
        parts = [x for x in SENT_END.split(tx) if x.strip()]
        for (s2, e2, sent) in split_text_by_time(tx, st, en, parts, hk):
            sent = sent.strip()
            if (e2 - s2) <= max_sec and len(sent) <= max_chars:
                out.append((s2, e2, sent))
                continue
            # まだ長い文は読点で分ける
            chunks, cur = [], u""
            for ko in kire_me_erabu(hk, kugiri(sent, 0), max_chars):
                cur += ko
                if len(cur) >= max_chars * 0.45:
                    chunks.append(cur)
                    cur = u""
            if cur:
                if chunks:
                    chunks[-1] += cur
                else:
                    chunks.append(cur)
            # ■ 句読点の無い所では、**切らない**（2026-10-09・本人の動画で特定）
            #
            # 長い文に「、」が無いとき、ここは長さだけで真っ二つにしていた。
            # 「ルーデウスは」「この一件をただの」「つまりこの世界の」 ──
            # **声が止まらない所で字幕を切っていた。**
            #
            # 本人の第6回を数えたら、こうなっていた。
            #
            #   字幕の始まりが…          枚数    0.45秒超
            #   前が「。」＝文の切れ目     92枚     0枚 ( 0%)
            #   章カードの直後            12枚     0枚 ( 0%)
            #   前が「、」＝文の途中      149枚    13枚 ( 9%)
            #   前が句読点なし＝語の途中   13枚     7枚 (54%)
            #
            # **13枚しかない「語の途中で切った」が、上位7件をぜんぶ作っていた。**
            # 2.11秒 1.75秒 1.63秒 1.34秒 1.01秒 0.93秒 0.80秒 ── 全部これ。
            #
            # 止まらない所には合わせ先の「間」が無い。だから合うはずがない。
            # 7回「推測を上手くする」をやったが、**推測してはいけない所だった。**
            #
            # 切らなければ字幕は長くなるが、2行に折り返せば読める。
            # 「ルーデウスは」だけで1枚より、そのほうが字幕としても良い。
            if len(chunks) < 2:
                chunks = [sent]
            out.extend(split_text_by_time(sent, s2, e2, chunks, hk))
    return out


KUTEN = re.compile(u"(?<=[、。！？])")


def owari_bun(x):
    """「。」「！」「?」で終わっているか（＝文の終わり）。"""
    return x.rstrip().endswith((u"。", u"！", u"？"))


def kugiri(tx, moji=0):
    u"""文を区切る。「。」は必ず切り、「、」は moji 文字を超えないように切る。

    ・「。」「！」「？」は必ず切る（ここは絶対）
    ・「、」は、次を足すと moji 文字を超えるときに、その手前の「、」で切る
    ・「、」が1つも無くて moji 文字を超える文は、切らずにそのまま返す
      （切る場所が無い。途中で切ると字幕が読めなくなる）

        >>> kugiri(u"3期の第11話で、ほんの数分だけ映ったあの老人は、その人生の50年で、", 20)
        「3期の第11話で、」/「ほんの数分だけ映ったあの老人は、」/「その人生の50年で、」

    短すぎる切れ端をくっつけるのは split_by_kuten の仕事。
    そこでは尺(秒)も見るので、文字数だけのここでは切るだけにしておく。
    """
    out = []
    # ① まず「。！？」で文に割る（区切り文字は前に付ける）
    for bun in re.findall(u"[^。！？]*[。！？]+|[^。！？]+", tx):
        if not bun.strip():
            continue
        # ② その中を「、」で小片に割る（「、」は前に付ける）
        if not moji:
            # moji=0 は「「、」ごとに切る」＝前までの動き
            for ko in re.findall(u"[^、]*、|[^、]+", bun):
                if ko.strip():
                    out.append(ko)
            continue
        acc = u""
        for ko in re.findall(u"[^、]*、|[^、]+", bun):
            if acc and disp_len(acc) + disp_len(ko) > moji:
                out.append(acc)      # ここまでは「、」で終わっている
                acc = ko
            else:
                acc += ko
        if acc.strip():
            out.append(acc)
    return [x for x in out if x.strip()]


# ■ 字幕の切れ目で、声も一息つかせる（2026-11-18・本人の選択）
#
#   > この部分が音ズレしているので、もう一度すべて音ズレがないか見て確認し完璧に修正してください。
#
#   本人の型は1文が長く、読み上げが「、」で止まらない所が多い。止まらない所の切れ目は
#   時刻を推測するしかなく、それがずれの元だった（v195 のログで最後まで残った10か所は全部これ）。
#   本人に3つの道を聞き、「切れ目で声も一息つく」を選んでもらった:
#
#     字幕の切れ目になる「、」だけを、声用の台本で「。」にして読ませる（字幕の文字は「、」のまま）。
#     切れ目では読み上げが必ず止まるので、字幕はその「間」に乗る。推測で切る所が無くなる。
#
#   切れ目は台本の文字だけで決める（声を作る前に決めるため）。決め方は字幕の切り方と同じ:
#   句読点で割る → 字幕の最短（8文字）以下の切れはしは後ろへ（「。」はまたがない）。
#   字幕の道具（kire_me_erabu）は「声が止まった所でだけ切る」ので、ここで止めた所が切れ目になる。
KUTOU_TEN = u"、。！？"
# 声用の台本で作った音声か（台本_読み上げ用_声.txt があるとき）。main が決める。
#   そのときは ①切れはしを「切れ目の所だけ」で割る（koe_kiri_yotei）②1行ずつの音声を
#   長い間（KOE_SAITAN 秒以上＝「。」の間）でだけ区切る ③字幕もその切れはしでだけ切る。
#   切れ目の数と長い間の数がそろうので、切れはしは1つずつ順に当たる（推測が残らない）。
KOE_MODE = [False]
KOE_MIJIKA = [8]
KOE_FILE = u"台本_読み上げ用_声.txt"
# 声を作ったときに読ませた台本の控え（メニューが 音声\ に置く・2026-11-18）。
# 声用の道は、声が本当に声用の台本から作られたときだけ通る（koe_onaji）。
KOE_MOTO = u"声のもと.txt"


def koe_onaji(koe_path, audio_path):
    u"""声用の台本と、いまの声を作ったときの台本（音声\声のもと.txt）が同じか。

    ■ なぜ（2026-11-18・本人の v197 のログ）
      Z は「台本は前回と同じで、merged.wav もあります」と声づくりを飛ばした。
      声用の台本の道は、**声が字幕の切れ目で一息ついている**ことが前提なので、
      古い声（「、」で止まらない声）にこの道を当てると、止まっていない所を切れ目に選んでしまう。
      声を作ったときの台本の控えと同じときだけ、声用の道に入る。
    戻り値 (同じか, 控えの道)
    """
    moto = os.path.join(os.path.dirname(os.path.abspath(audio_path or u".")), KOE_MOTO)
    # 新しい並びでは、声のもと（確認不要の控え）は 99_確認不要\その他 に置く（2026-11-20）
    moto2 = os.path.join(HERE, SONOTA_DIR, KOE_MOTO)
    if not os.path.exists(moto) and os.path.exists(moto2):
        moto = moto2
    if not (koe_path and os.path.exists(koe_path) and os.path.exists(moto)):
        return False, moto

    def yomu(p):
        return u"\n".join(x.strip() for x in io.open(p, encoding="utf-8-sig").read()
                          .replace(u"\r\n", u"\n").split(u"\n") if x.strip())
    try:
        return yomu(koe_path) == yomu(moto), moto
    except Exception:
        return False, moto
try:
    KOE_SAITAN = [float(os.environ.get(u"MS_KOE_SAITAN", u"0.22"))]
except Exception:
    KOE_SAITAN = [0.22]


def koe_kiri_yotei(tx, mijika=8):
    u"""台本の1段落を、字幕の切れはしの並びにする（文字だけで決める。split_by_kuten と同じ決まり）。"""
    hit = kugiri(tx, 0)
    i = 0
    while mijika and i < len(hit):
        if disp_len(hit[i]) > mijika or (owari_bun(hit[i]) and i < len(hit) - 1):
            i += 1
            continue
        if i < len(hit) - 1 and not owari_bun(hit[i]):
            hit[i + 1] = hit[i] + hit[i + 1]
            del hit[i]
        elif i > 0 and not owari_bun(hit[i - 1]):
            hit[i - 1] = hit[i - 1] + hit[i]
            del hit[i]
            i -= 1
        else:
            break
    return hit


def koe_daihon_gyou(sub, tts, mijika=8):
    u"""字幕用の1段落と読み上げ用の1段落から、声用の1段落を作る。

    字幕の切れ目になる「、」を「。」にする。句読点の数が字幕用と読み上げ用で違うときは
    （どの「、」が対応するか分からないので）そのまま返し、2つ目に False を返す。
    """
    hit = koe_kiri_yotei(sub, mijika)
    kiri, n = set(), 0
    for j, pc in enumerate(hit):
        n += sum(1 for ch in pc if ch in KUTOU_TEN)
        if j < len(hit) - 1 and pc.rstrip() and pc.rstrip()[-1] == u"、":
            kiri.add(n - 1)                      # 切れ目の「、」の通し番号
    s_ten = [ch for ch in sub if ch in KUTOU_TEN]
    t_ix = [i for i, ch in enumerate(tts) if ch in KUTOU_TEN]
    if len(s_ten) != len(t_ix):
        return tts, False
    tl = list(tts)
    for o in kiri:
        if tl[t_ix[o]] == u"、":
            tl[t_ix[o]] = u"。"
    return u"".join(tl), True


def koe_kiri_jissoku(slots, kabe, hayasa_omomi=0.25):
    u"""声用の台本の音声で、段落の中の字幕の切れ目を**測って**置く（2026-11-18）。

    ■ なぜ（材料で確かめた）
      koe_kiri_awase は merged.wav の上で「見当」から長い間を探す。見当は文の頭
      （place_in_chunk）から割るので、段落の途中で 1秒 遅れていた所があり
      （乱数3 の 131〜140秒）、近くの別の間（切れはしの中の 0.22秒の息継ぎ）を選んで
      最大 1.9秒 ずれた。

      ところが答えは手元にある。kugiri_tsukiawase は 1行ずつの音声と merged.wav の
      **声のかたまりを1つずつ対応づけて**、数と長さを確かめている（声は1サンプルも
      変えていない）。声用の台本は切れ目ごとに「。」で読むので、切れ目は
      **かたまりの切れ目そのもの**。1行ずつの音声の中で切れ目の間を選べば、
      その次のかたまりの merged.wav での頭が、そのまま切れ目になる。見当も寄せも要らない。

    ■ 切れ目の選び方（段落の中だけ・切れはしの数だけ）
      1行ずつの音声のかたまりの間から、切れはしの数−1 個を順番どおりに選ぶ。
      点は「選んだ間の長さ（1秒まで）の合計 − hayasa_omomi × 切れはしごとの読む速さの外れ」。
      読む速さの外れ ＝ |log(その切れはしの声の秒数 ÷ (段落の平均の秒/字 × 文字数))|。
      「。」の間は 0.5秒 前後・「、」の息継ぎは 0.25秒 まで（本物の実測）なので、
      本物ではほぼ間の長さだけで決まる。読む速さは、長さが同じくらいのときの決め手。

      ■ 見当からの距離ではなく、**切れはしごとの速さ**で比べる（材料で確かめた）
        最初は「段落の頭から文字数の比で積み上げた見当」からの距離にしていた。
        材料（乱数1）の段落で、本物の切れ目 0.30秒 と切れはしの中の息継ぎ 0.29秒 が並び、
        積み上げの見当が前の切れはしの読む速さの違いを引きずって、息継ぎのほうを選んだ
        （最大 2.62秒）。切れはしごとの速さなら、取り違えた切れはしは
        「21文字を 1.21秒（平均の 0.37倍）」になるので、はっきり区別できる。
      数が足りない段落は測らない（DP に回す）。

    戻り値 (slots, 測って置いた切れ目の数, 置いた時刻の並び, 測った段落の数, 測れなかった段落の数,
            選んだ間のうち 0.15秒 より短いものの数)
    """
    n_kat = len(TSUKI_KATAMARI)
    if not n_kat or len(slots) < 2 or not kabe or len(kabe) < n_kat:
        return slots, 0, [], 0, 0, 0
    kugiri = [slots[0][0]] + [st + du for (st, du, _t) in slots]
    # 段落 g の最初の字幕は、kugiri のどこか（段落の頭の時刻に 0.06秒 以内）
    atama = []
    for g in range(n_kat):
        w0 = kabe[g]
        hit = [i for i in range(len(slots)) if abs(kugiri[i] - w0) <= 0.06]
        atama.append(hit[0] if hit else None)
    atama.append(len(slots))
    oita, dan, nuke, mijikai = [], 0, 0, 0
    for g in range(n_kat):
        s0, s1 = atama[g], atama[g + 1]
        if s0 is None or s1 is None or s1 <= s0:
            nuke += 1
            continue
        n = s1 - s0
        if n <= 1:
            continue
        r, m = TSUKI_KATAMARI[g]
        if len(r) < n:
            nuke += 1
            continue
        # かたまりの間（c と c+1 のあいだ）と、そこまでの声の秒数
        koe_t, ma = 0.0, []
        for c in range(len(r) - 1):
            koe_t += r[c][1] - r[c][0]
            ma.append((r[c + 1][0] - r[c][1], koe_t))
        V = koe_t + (r[-1][1] - r[-1][0])
        moji = [max(1, disp_len(slots[i][2] or u"")) for i in range(s0, s1)]
        zen = float(sum(moji))
        byou_ji = V / zen                     # 段落の平均の 秒/字

        def hazure(d, c):
            return abs(math.log(max(0.05, d) / (byou_ji * c)))

        K, M = n - 1, len(ma)
        if M < K:
            nuke += 1
            continue
        NEG = -float("inf")
        # dp[k][j] … k 番目の切れ目を j 番目の間に置いたときの、そこまでのいちばん高い点
        dp = [[NEG] * M for _ in range(K + 1)]
        mo = [[None] * M for _ in range(K + 1)]
        for j in range(M):
            L, vt = ma[j]
            dp[1][j] = min(1.0, L) - hayasa_omomi * hazure(vt, moji[0])
        for k in range(2, K + 1):
            for j in range(k - 1, M):
                L, vt = ma[j]
                best, bj = NEG, None
                for j2 in range(k - 2, j):
                    if dp[k - 1][j2] == NEG:
                        continue
                    ten = dp[k - 1][j2] - hayasa_omomi * hazure(vt - ma[j2][1], moji[k - 1])
                    if ten > best:
                        best, bj = ten, j2
                if bj is not None:
                    dp[k][j], mo[k][j] = best + min(1.0, L), bj
        saigo, sj = NEG, None
        for j in range(K - 1, M):
            if dp[K][j] == NEG:
                continue
            ten = dp[K][j] - hayasa_omomi * hazure(V - ma[j][1], moji[K])
            if ten > saigo:
                saigo, sj = ten, j
        if sj is None:
            nuke += 1
            continue
        erabi = [sj]
        for k in range(K, 1, -1):
            erabi.append(mo[k][erabi[-1]])
        erabi.reverse()
        mijikai += sum(1 for c in erabi if ma[c][0] < 0.15)
        for kk2, c in enumerate(erabi):
            t = max(0.0, m[c + 1][0] - LEAD)
            kugiri[s0 + 1 + kk2] = t
            oita.append(t)
        dan += 1
    for i in range(1, len(kugiri)):
        if kugiri[i] <= kugiri[i - 1] + 0.12:
            kugiri[i] = kugiri[i - 1] + 0.12
    out = [(kugiri[i], max(0.12, kugiri[i + 1] - kugiri[i]), slots[i][2])
           for i in range(len(slots))]
    return out, len(oita), sorted(oita), dan, nuke, mijikai


def koe_kiri_awase(slots, ikari, sils, saitan, mado=3.0, batsu=3.0, omomi=6.0, kabe=None):
    u"""声用の台本の音声で、字幕の切れ目を**長い間**（「。」の間）にそのまま合わせる。

    段落の境目（錨）と錨のあいだごとに、中の切れ目と、中の長い間（saitan 秒以上の無音）を
    **順番を崩さずに**対応づける。合わせ先は「間の右端（次の声の LEAD 秒前）」。

    ■ 近さより**間の長さ**で選ぶ（材料で確かめた）
      切れ目は「。」として読ませた所なので、間はいちばん長い。最初は「いちばん近い間」に
      していて、見当が1秒遅れた所で**1つずつ後ろの間**（切れはしの中の 0.22秒の息継ぎ）に
      ずれた（乱数3 で 1.90秒）。費用は「近さ − omomi×間の長さ」で、長い間を先に取る。
      近くに長い間が無い切れ目（mado 秒より遠い）は動かさない（batsu）。

    ■ 壁（kabe）は**測った段落の境目だけ**にする（2026-11-18・材料で確かめた）
      錨（ikari）は字幕の頭ぜんぶで、その中の文の頭は place_in_chunk の**見当**。
      それを壁にしていたので、見当が 1.8秒 外れた文の頭を誰も直せず、
      となりの字幕が 0.12秒 に潰れていた（乱数3 の 416秒・最大 2.06秒）。
      声用の台本では文の頭も「。」の間なので、段落の中の切れ目は全部この DP で合わせる。
      kabe を渡さないときは、前のとおり錨ぜんぶを壁にする。

    戻り値 (slots, 動かした数, いちばん大きく動かした秒数, 合わせた時刻の並び)
      合わせた時刻には、壁ではない錨の**動いたあとの時刻**も入る（呼び出し側が錨を付け直す）。
    """
    if len(slots) < 2 or not sils:
        return slots, 0, 0.0, []
    kugiri = [slots[0][0]] + [st + du for (st, du, _t) in slots]
    nagasa_k = {}
    for (a, b) in sils:
        if b - a >= saitan:
            c = max(a + 0.02, b - LEAD)
            nagasa_k[c] = max(nagasa_k.get(c, 0.0), b - a)
    kouho = sorted(nagasa_k)
    ik = sorted(ikari or [])

    def ikari_ka(t):
        return any(abs(t - x) <= 0.06 for x in ik)

    if kabe is None:
        kb = ik
    else:
        kb = sorted(kabe)
    moto_ikari = [i for i in range(1, len(kugiri) - 1) if ikari_ka(kugiri[i])]

    def kabe_ka(t):
        return any(abs(t - x) <= 0.06 for x in kb)

    kabe = sorted(set([kugiri[0], kugiri[-1]] + kb))
    ugoita, ichiban, awaseta = 0, 0.0, []
    for z in range(len(kabe) - 1):
        A, B = kabe[z], kabe[z + 1]
        naka = [i for i in range(1, len(kugiri) - 1)
                if A + 0.01 < kugiri[i] < B - 0.01 and not kabe_ka(kugiri[i])]
        if not naka:
            continue
        ks = [c for c in kouho if A + 0.15 < c < B - 0.15]
        n, m = len(naka), len(ks)
        # dp[i][j] … 切れ目 i 個・候補 j 個まで見たときの いちばん小さい費用
        INF = float("inf")
        dp = [[INF] * (m + 1) for _ in range(n + 1)]
        mo = [[None] * (m + 1) for _ in range(n + 1)]
        for j in range(m + 1):
            dp[0][j] = 0.0
        for i in range(1, n + 1):
            dp[i][0] = dp[i - 1][0] + batsu
            mo[i][0] = (i - 1, 0, None)
            for j in range(1, m + 1):
                c1, k1 = dp[i][j - 1], (i, j - 1, None)      # 候補 j を使わない
                c2 = dp[i - 1][j] + batsu                    # 切れ目 i を動かさない
                if c2 < c1:
                    c1, k1 = c2, (i - 1, j, None)
                sa = abs(kugiri[naka[i - 1]] - ks[j - 1])
                if sa <= mado:
                    # 切れ目 i を候補 j に合わせる。長い間ほど安い
                    c3 = dp[i - 1][j - 1] + sa - omomi * min(1.0, nagasa_k[ks[j - 1]])
                    if c3 < c1:
                        c1, k1 = c3, (i - 1, j - 1, j - 1)
                dp[i][j], mo[i][j] = c1, k1
        i, j = n, m
        atari = {}
        while i > 0:
            pi, pj, use = mo[i][j]
            if use is not None:
                atari[naka[i - 1]] = ks[use]
            i, j = pi, pj
        for idx, t in atari.items():
            if abs(kugiri[idx] - t) > 0.005:
                ugoita += 1
                ichiban = max(ichiban, abs(kugiri[idx] - t))
            kugiri[idx] = t
            awaseta.append(t)
    for i in range(1, len(kugiri)):
        if kugiri[i] <= kugiri[i - 1] + 0.12:
            kugiri[i] = kugiri[i - 1] + 0.12
    if kabe is not None:
        # 壁ではない錨（文の頭）は、動いたあとの時刻で錨に戻す
        awaseta = sorted(set(awaseta + [kugiri[i] for i in moto_ikari]))
    out = [(kugiri[i], max(0.12, kugiri[i + 1] - kugiri[i]), slots[i][2])
           for i in range(len(slots))]
    return out, ugoita, ichiban, sorted(awaseta)


def koe_daihon_tsukuru(sub_path, tts_path, out_path, mijika=8):
    u"""声用の台本（読み上げ用の、字幕の切れ目の「、」を「。」にしたもの）を書く。

    戻り値 (段落の数, 「。」にした数, 合わせられなかった段落の番号)。
    """
    def dan(p):
        return [x.strip() for x in io.open(p, encoding="utf-8-sig").read()
                .replace(u"\r\n", u"\n").split(u"\n") if x.strip()]
    sub, tts = dan(sub_path), dan(tts_path)
    if len(sub) != len(tts):
        return len(tts), 0, [u"段落の数が違います（字幕用 %d／読み上げ用 %d）" % (len(sub), len(tts))]
    out, kazu, nuke = [], 0, []
    for n, (a1, b1) in enumerate(zip(sub, tts)):
        c1, ok = koe_daihon_gyou(a1, b1, mijika)
        if not ok:
            nuke.append(n + 1)
        kazu += sum(1 for x, y in zip(b1, c1) if x != y)
        out.append(c1)
    io.open(out_path, "w", encoding="utf-8", newline=u"").write(u"\r\n\r\n".join(out) + u"\r\n")
    return len(out), kazu, nuke


def split_by_kuten(slots, saitan=1.1, moji=0, mijika=0):
    """スロットを句読点で割る。

    1文に1枚だと、文の前半と後半で写っているべき人が違っても
    片方しか出せない。句読点で割ると、その両方に絵を当てられる。

    切ったあと、短すぎるものは「後ろ」にくっつける。
      ・mijika 文字以下のもの
      ・saitan 秒より短いもの
    どちらも、0.5秒で絵が変わると読めないため。
    ただし「。」で終わっているものは動かさない（「。」は必ず切る）。

    尺は文字数の比で分ける。丸めの誤差は最後で吸収する
    （合計がずれると音と絵がずれる）。
    """
    # 測った長さを、切れはしの本文で引けるようにする（使い切らない）
    jm = jissoku_hikidashi()
    KOMA_TSUKATTA[0] = KOMA_TSUKATTA[1] = 0
    del KOMA_JISSOKU[:]

    out = []
    for (s0, du, tx) in slots:
        # 声用の台本の音声は、切れ目の所（声が必ず止まった所）でだけ切る
        piece = koe_kiri_yotei(tx, KOE_MIJIKA[0]) if KOE_MODE[0] \
            else kire_me_erabu(jm, kugiri(tx, moji), 30)
        # ■ 切れはしが1つのコマも「測った」に数える（2026-10-07）
        #
        # 前は len(piece) < 2 のコマを、問答無用で「測っていない」にしていた。
        # **338枚中216枚がそれ**で、その区間は丸ごと
        # 「文字数で見当を作り直す」ほうへ落ちていた。
        # （測った見当を使えた区間は 114中11しかなかった）
        # 切れはしが1つでも、その長さが測れていれば測れている。
        hit = list(piece)
        # ① 1行ずつの音声で測った長さがあれば、それで割る（当てずっぽうをしない）
        byou = [jissoku_hitotsu(jm, x) for x in piece]
        if all(b is not None for b in byou) and sum(byou) > 0:
            kei3 = float(sum(byou))
            hik = [du * (b / kei3) for b in byou]
            KOMA_TSUKATTA[0] += len(piece)
            jis = True
        elif len(piece) < 2:
            hik = [du]
            KOMA_TSUKATTA[1] += 1
            jis = False
        else:
            # ② 測れていない所だけ、今までどおり文字数で割る
            n = [max(1, disp_len(x)) for x in piece]
            tot = float(sum(n))
            hik = [du * (x / tot) for x in n]
            KOMA_TSUKATTA[1] += len(piece)
            jis = False
        # 短いものをくっつける
        #
        # ■ 「と、」だけで1枚になっていた（2026-10-07・本人の指摘）
        #
        #   見た目.txt の「字幕の最短」が 0 だったので mijika=0 になり、
        #   **この仕組みが一度も動いていなかった。**
        #   その結果「と、」の2文字に絵が1枚・2秒割り当てられ、
        #   本人に「意味が分からない」と言われた。
        #
        # ■ 最後の1つがくっつかない作りだった
        #
        #   `i < len(hit) - 1` なので、**いちばん後ろは一度も見ない。**
        #   後ろが短いときは、くっつける先が後ろに無いので**前に**くっつける。
        i = 0
        while mijika and i < len(hit):
            mijikai = (disp_len(hit[i]) <= mijika) or (hik[i] < saitan)
            if not mijikai or owari_bun(hit[i]) and i < len(hit) - 1:
                i += 1
                continue
            if i < len(hit) - 1 and not owari_bun(hit[i]):
                hit[i + 1] = hit[i] + hit[i + 1]      # 後ろにくっつける
                hik[i + 1] += hik[i]
                del hit[i], hik[i]
                # i は進めない。くっついた先も短いかもしれないので、もう一度見る。
            elif i > 0 and not owari_bun(hit[i - 1]):
                # ■ 「。」をまたいでくっつけない（2026-10-14・本人の指定）
                #
                # > ただし、中途半端にくっつけないように、
                # > 「。」や「、」で字幕の区切りを作ってください。
                #
                # 前は、前の切れはしが「。」で終わっていてもくっつけていた。
                # 文が終わっている所に次の文の頭をつなぐと、
                # **1枚の字幕に2つの文が混ざる。** それが中途半端。
                # 文の中でだけくっつける。
                hit[i - 1] = hit[i - 1] + hit[i]      # 後ろが無いので前に
                hik[i - 1] += hik[i]
                del hit[i], hik[i]
                i -= 1
            else:
                break                                  # 1つしか無い。そのまま
        # 丸めの誤差を最後で吸収する
        sa = du - sum(hik)
        hik[-1] += sa
        t = s0
        for x, d in zip(hit, hik):
            out.append([t, d, x])
            KOMA_JISSOKU.append(jis)
            t += d
    return out

def build_slots(cues, total, target):
    """字幕の切れ目に合わせて、target秒前後のスロットに区切る。"""
    if cues:
        starts = [0.0]
        st, ce = cues[0][0], cues[0][1]
        texts, cur = [], []
        for i, (cs, cend, ct) in enumerate(cues):
            cur.append(ct)
            ce = cend
            nxt = cues[i + 1][1] if i + 1 < len(cues) else None
            close = (nxt is None) or (abs((nxt - st) - target) > abs((ce - st) - target))
            if close and i + 1 < len(cues):
                starts.append(cues[i + 1][0])
                texts.append(u" ".join(cur))
                cur = []
                st = cues[i + 1][0]
        texts.append(u" ".join(cur))
        slots = []
        for i, s0 in enumerate(starts):
            e0 = starts[i + 1] if i + 1 < len(starts) else max(total, s0 + 0.8)
            slots.append([s0, e0 - s0, texts[i] if i < len(texts) else u""])
    else:
        say(u"subtitle.srt が無いので、%.1f秒ごとの等間隔で割り当てます。" % target)
        slots, t = [], 0.0
        while t < total - 0.05:
            d = min(target, total - t)
            slots.append([t, d, u""])
            t += d

    # 長すぎるスロットは target ごとに分ける(本文も文字数の比で分ける)
    out = []
    for (s0, du, tx) in slots:
        n = int(du / (target * 1.8)) + 1
        if n == 1:
            out.append([s0, du, tx])
            continue
        # ■ ここでも句読点の無い所で切っていた（2026-10-09・2か所目）
        #
        # refine_cues で「切らない」ようにしたのに、**そのあとのここで切り直して**
        # いた。本人の v146 のログは
        #
        #     ○ 字幕はすべて「。」か「、」の所で切れています
        #
        # と出したのに、採点.txt には
        #
        #     [020] ルーデウスとロキシーの間に生まれる子供を
        #
        # が残り、その直後が 2.11秒ずれたままだった。
        # **検査を入れた場所が間違っていた**（refine_cues の出口しか見ていない）。
        # 前に「後ろの工程が上書きしていた」で失敗したのと同じ形。
        #
        # ここも句読点のある所でだけ切る。無ければ切らない。
        pieces = None
        if tx:
            ko = kugiri(tx, 0)
            if len(ko) >= 2:
                # 「、」「。」の所でだけ、n個に近くなるようまとめ直す
                pieces, cur = [], u""
                hoshii = max(1, int(round(disp_len(tx) / float(n))))
                for x in ko:
                    cur += x
                    if disp_len(cur) >= hoshii and len(pieces) < n - 1:
                        pieces.append(cur)
                        cur = u""
                if cur:
                    if pieces:
                        pieces[-1] += cur
                    else:
                        pieces.append(cur)
        if not pieces:
            pieces = [tx]            # 切る所が無い。切らない
        pieces = [x for x in pieces if x.strip()]
        if not pieces:
            # セリフが無いスロットは、そのまま等分する
            for k in range(n):
                out.append([s0 + du * k / n, du / n, u""])
            continue
        # 尺はセリフの長さの比で割る(読む速さは一定なので、これがいちばん合う)
        for (a2, b2, piece) in split_text_by_time(tx, s0, s0 + du, pieces):
            out.append([a2, b2 - a2, piece])

    # 短すぎるスロットはくっつける(一瞬だけ映る絵を作らない)
    floor = max(1.3, target * 0.45)
    merged = []
    for idx, sl in enumerate(out):
        if merged and sl[1] < floor and (merged[-1][1] + sl[1]) <= target * 1.9:
            merged[-1][1] += sl[1]
            merged[-1][2] = (merged[-1][2] + sl[2]).strip()
            continue
        if sl[1] < floor and idx + 1 < len(out) and (out[idx + 1][1] + sl[1]) <= target * 2.1:
            out[idx + 1][1] += sl[1]
            out[idx + 1][2] = (sl[2] + out[idx + 1][2]).strip()
            continue
        merged.append(sl)
    t = 0.0
    for sl in merged:
        sl[0] = t
        t += sl[1]
    return merged


# ■ 「次だけは全部こちらで割り当てる」の旗（2026-10-18・本人の指定）
#
#   > 私が指定した時と字幕の長さが変わっているので、私の指定が逆に
#   > おかしくなっています。私が前指定した時の法則性から、次だけは
#   > 私の割り当てを無視し、あなた自ら全ての割り当てを行なってください
#
# 画像プランに `@@全部おまかせ　はい` と書いてある間だけ、
#   ・差し替え.txt（番号で留めた指定）
#   ・おまかせ.txt（前の回に機械が当てたもの。番号で留めてある）
#   ・画像プランの1行ずつの指定（#タグ）
# の**3つぜんぶを使わない。**
#
# **@@話数 は残す。** あれは「どの話の絵から選ぶか」という枠で、
# 1枚ずつの指定ではない。枠まで外すと全63話から選ぶことになり、
# 本人の指定の意図（話数の対応）まで捨ててしまう。
#
# 番号で留めた指定は、字幕の切り方が変わると**ずれる**。
# 文で留め直す仕組み(moji_de_sagasu)は入れてあるが、
# 文そのものが変わった所は留め直せない。だから一度白紙に戻す。
ZENBU_OMAKASE = [False]


def load_imageplan(path):
    """キーワード→画像 の対応表を読む。戻り値 (rules, default, focus)。

    「対象話数」を書いておくと、#指定はまずその話数の中から探す。

        @@話数\t無職転生Ⅲ 第13話, 無職転生Ⅲ 第11話

    台本がどの話数の内容かを先に決めてから、その中で人物や情景を
    照合する、という順番にするための指定。左に書いたものほど優先。

    何度でも書ける。書いたところから下の行に効くので、
    段落ごとに「この段落はⅡ第20話の話」と切り替えられる。
    話の場面が段落ごとに動く台本では、これが肝心。
    """
    rules, default, focus = [], [], []
    cur_focus = []
    for line in io.open(path, encoding="utf-8-sig", errors="replace").read().replace("\r\n", "\n").split("\n"):
        line = line.rstrip()
        if not line.strip() or line.lstrip().startswith(u"#"):
            continue
        if u"\t" in line:
            key, imgs = line.split(u"\t", 1)
        else:
            parts = re.split(r"[ \u3000]{2,}", line.strip(), maxsplit=1)
            if len(parts) < 2:
                continue
            key, imgs = parts
        k = key.strip()
        if k in (u"@@話数", u"@@対象話数"):
            # フォルダ名の並びは半角の「,」だけで区切る（全角の「、」は題名の一部）
            files = [x.strip() for x in imgs.split(u",") if x.strip()]
        else:
            files = [x.strip() for x in imgs.replace(u"、", u",").split(u",") if x.strip()]
        if not files:
            continue
        if k == u"@@全部おまかせ":
            ZENBU_OMAKASE[0] = files[0] not in (u"いいえ", u"no", u"0")
        elif k in (u"@@話数", u"@@対象話数"):
            # 何度でも書ける。書いたところから下の行に効く。
            cur_focus = files
            if not focus:
                focus = files          # 最初のものを全体の既定にする
        elif k == u"*":
            default = files
        else:
            rules.append([[x for x in k.split(u"|") if x], files, 0,
                          list(cur_focus)])
    return rules, default, focus


def load_enshutsu(path):
    u"""演出.txt を読む。区切りの種類ごとに、音とエフェクトを決める。

    書式:
        区切り <タブ> 種類 <タブ> 音のファイル <タブ> エフェクト <タブ> 秒数
    """
    out = {"kubun": {}, "sevol": 0.4, "aida": {}, "sezure": 0.0,
           "zentai": 0.0,
           "card": True, "card_byou": 1.5, "card_se": u"ドーン.mp3",
           "card_fx": u"暗転", "card_iro": u"000000", "card_hidari": 0.5,
           "card_nuki": True,
           "bgm": u"", "bgmvol": 0.10, "bgmfade": 3.0, "bgmduck": True}
    if not os.path.exists(path):
        return out
    for line in io.open(path, encoding="utf-8-sig", errors="replace").read() \
            .replace("\r\n", "\n").split("\n"):
        t = line.strip()
        if not t or t.startswith(u"#") or u"\t" not in t:
            continue
        c = [x.strip() for x in t.split(u"\t")]
        if c[0] == u"区切り" and len(c) >= 5:
            try:
                dur = max(0.0, min(1.0, float(c[4])))
            except ValueError:
                dur = 0.2
            out["kubun"][c[1]] = {"se": c[2], "fx": c[3], "dur": dur}
        elif c[0] == u"効果音の音量" and len(c) >= 2:
            try:
                out["sevol"] = max(0.0, min(2.0, float(c[1])))
            except ValueError:
                pass
        elif c[0] == u"間隔" and len(c) >= 3:
            try:
                out["aida"][c[1]] = max(0.0, float(c[2]))
            except ValueError:
                pass
        elif c[0] == u"章タイトル" and len(c) >= 2:
            out["card"] = c[1] not in (u"いいえ", u"なし", u"0", u"off", u"OFF")
        elif c[0] == u"作品の頭の画面" and len(c) >= 2:
            out["daiji"] = c[1] not in (u"いいえ", u"なし", u"0", u"off", u"OFF")
        elif c[0] == u"作品の頭の帯の色" and len(c) >= 2:
            out["daiji_iro"] = c[1]
        elif c[0] == u"章タイトルの秒数" and len(c) >= 2:
            try:
                out["card_byou"] = max(0.3, min(6.0, float(c[1])))
            except ValueError:
                pass
        elif c[0] == u"章タイトルの音" and len(c) >= 2:
            out["card_se"] = c[1]
        elif c[0] == u"章タイトルのエフェクト" and len(c) >= 2:
            out["card_fx"] = c[1]
        elif c[0] == u"章タイトルの色" and len(c) >= 2:
            out["card_iro"] = c[1]
        elif c[0] == u"章タイトルの絵の幅" and len(c) >= 2:
            try:
                out["card_hidari"] = max(0.2, min(0.8, float(c[1])))
            except ValueError:
                pass
        elif c[0] == u"章タイトルの背景抜き" and len(c) >= 2:
            out["card_nuki"] = c[1] not in (u"いいえ", u"なし", u"0", u"off", u"OFF")
        elif c[0] == u"演出の間隔" and len(c) >= 2:
            try:
                out["zentai"] = max(0.0, float(c[1]))
            except ValueError:
                pass
        elif c[0] == u"効果音のずれ" and len(c) >= 2:
            try:
                out["sezure"] = max(-1.0, min(1.0, float(c[1])))
            except ValueError:
                pass
        elif c[0] == u"BGM" and len(c) >= 2:
            out["bgm"] = c[1]
        elif c[0] == u"BGMの音量" and len(c) >= 2:
            try:
                out["bgmvol"] = max(0.0, min(2.0, float(c[1])))
            except ValueError:
                pass
        elif c[0] == u"BGMのフェード" and len(c) >= 2:
            try:
                out["bgmfade"] = max(0.0, min(30.0, float(c[1])))
            except ValueError:
                pass
        elif c[0] == u"BGM控えめ" and len(c) >= 2:
            out["bgmduck"] = c[1] not in (u"いいえ", u"なし", u"0", u"off", u"OFF")
    return out


def kimeru_basho(rows, starts, chaps, en):
    u"""どの切り替わりが、どの種類かを決める。

      章  … 画面表示.txt の章が切り替わるところ（いちばん強い）
      。  … 前のセリフが「。」「！」「？」で終わっているところ
      、  … それ以外の切り替わり

    同じ絵が続くところは、そもそも切り替わりではないので何もしない。
    """
    n = len(rows)
    kind = {}
    if chaps:
        hon = [r[2] for r in rows]
        for (key, _title, _eps) in chaps:
            for i in range(n):
                if key in rows[i][2]:
                    j = shou_atama(hon, i, _title)
                    if j > 0:
                        kind[j] = u"章"
                    break
    for i in range(1, n):
        if i in kind:
            continue
        if rows[i][1] == rows[i - 1][1]:
            continue
        mae = rows[i - 1][2].rstrip()
        kind[i] = u"。" if mae.endswith((u"。", u"！", u"？")) else u"、"
    for k, aida in (en.get("aida") or {}).items():
        if aida <= 0:
            continue
        last = -1e9
        for i in sorted([x for x in kind if kind[x] == k]):
            if starts[i] - last < aida:
                del kind[i]
            else:
                last = starts[i]
    # 種類ごとの間引きだけだと、「。」と「、」がそれぞれ別に数えるので、
    # 合わせると倍の密度になる。最後に全体でもう一度間引く。
    # 章は話の変わり目なので必ず残し、時計もそこで進める。
    # 演出.txt に書かれていない種類（いまの「、」など）は、
    # そもそも何も出ないので、ここで落としておく。
    # 残したままだと、間引きの「前回の時刻」をそれが進めてしまい、
    # 本当に出したい「。」まで消えてしまう。
    aru = set(en.get("kubun") or {})
    for i in [x for x in kind if kind[x] not in aru]:
        del kind[i]
    zentai = en.get("zentai", 0.0)
    if zentai > 0:
        last = -1e9
        for i in sorted(list(kind)):
            if kind[i] == u"章":
                last = starts[i]
                continue
            if starts[i] - last < zentai:
                del kind[i]
            else:
                last = starts[i]
    return kind


def se_wav_ready(name, vol, work, cache):
    u"""効果音を 44100Hz・モノラルの wav にそろえ、立ち上がりも測る。

    立ち上がりを返すのは、ファイルの頭ではなく「音が鳴った瞬間」を
    絵の切り替わりに合わせるため。カメラもはさみも、ファイルの先頭から
    少し遅れて鳴るので、そのぶん前に置く。
    """
    if not name or name == u"なし":
        return None, 0.0
    if name in cache:
        return cache[name]
    src = None
    for d in (os.path.join(HERE, u"効果音"), HERE):
        cand = os.path.join(d, name)
        if os.path.exists(cand):
            src = cand
            break
    if src is None:
        say(u"効果音のファイルが見つかりません: %s" % name)
        cache[name] = (None, 0.0)
        return None, 0.0
    out = os.path.join(work, "se_%d.wav" % len(cache))
    run([need("ffmpeg"), "-y", "-loglevel", "error", "-i", src,
         "-af", "volume=%.3f" % vol, "-ar", "44100", "-ac", "1", out])
    atk = 0.0
    try:
        import wave, struct
        w = wave.open(out, "rb")
        sr = w.getframerate()
        d = w.readframes(w.getnframes())
        w.close()
        v = struct.unpack("<%dh" % (len(d) // 2), d)
        if v:
            th = max(abs(x) for x in v) * 0.2
            for idx, x in enumerate(v):
                if abs(x) >= th:
                    atk = idx / float(sr)
                    break
    except Exception:
        pass
    cache[name] = (out, atk)
    return out, atk


def insert_silence(src, out, basho):
    u"""声に無音をはさむ。basho は (元の時刻, 秒数) の並び。

    章タイトルのカードで映像が 1.5秒 伸びるので、声にも同じだけ
    無音を入れないと、そこから先がまるごとずれる。
    サンプル単位で入れるので、ずれは出ない。
    """
    import wave, array
    f = wave.open(src, "rb")
    sr, ch, sw = f.getframerate(), f.getnchannels(), f.getsampwidth()
    d = f.readframes(f.getnframes())
    f.close()
    if sw != 2:
        return None
    v = array.array("h")
    v.frombytes(d)
    if sys.byteorder == "big":
        v.byteswap()
    out_v = array.array("h")
    ima = 0
    for (t0, byou) in sorted(basho):
        i = min(len(v), int(round(t0 * sr)) * ch)
        i -= i % ch
        out_v.extend(v[ima:i])
        out_v.extend(array.array("h", [0]) * (int(round(byou * sr)) * ch))
        ima = i
    out_v.extend(v[ima:])
    if sys.byteorder == "big":
        out_v.byteswap()
    o = wave.open(out, "wb")
    o.setnchannels(ch)
    o.setsampwidth(2)
    o.setframerate(sr)
    o.writeframes(out_v.tobytes())
    o.close()
    return out


def build_se_track(uchikomi, total, out, zure=0.0):
    u"""効果音を、鳴らす時刻に貼りつけた1本のwavにする。

    adelay を何百個も並べるとフィルタグラフが大きくなりすぎるので、
    無音のバイト列に貼りつける形で作る。重なったところは足し合わせる。
    """
    import wave, struct
    sr = 44100
    buf = bytearray(int(total * sr) * 2)
    body = {}
    for (t, wav, atk) in uchikomi:
        if wav is None:
            continue
        if wav not in body:
            w = wave.open(wav, "rb")
            body[wav] = w.readframes(w.getnframes())
            w.close()
        se = body[wav]
        off = int(max(0.0, t + zure - atk) * sr) * 2
        if off >= len(buf):
            continue
        end = min(off + len(se), len(buf))
        a = bytearray(buf[off:end])
        b = se[:end - off]
        for k in range(0, len(a) - 1, 2):
            x = struct.unpack_from("<h", a, k)[0] + struct.unpack_from("<h", b, k)[0]
            struct.pack_into("<h", a, k, max(-32768, min(32767, x)))
        buf[off:end] = a
    o = wave.open(out, "wb")
    o.setnchannels(1)
    o.setsampwidth(2)
    o.setframerate(sr)
    o.writeframes(bytes(buf))
    o.close()
    return out


def bgm_sagasu(name):
    u"""BGM のファイルを探す。BGM フォルダ → 効果音フォルダ → 直下 の順。"""
    if not name or name in (u"なし", u"無し"):
        return None
    for d in (os.path.join(HERE, u"BGM"), os.path.join(HERE, u"効果音"), HERE):
        cand = os.path.join(d, name)
        if os.path.exists(cand):
            return cand
    # 拡張子を書き忘れていても拾う
    base = os.path.splitext(name)[0].lower()
    for d in (os.path.join(HERE, u"BGM"), HERE):
        if not os.path.isdir(d):
            continue
        for f in sorted(os.listdir(d)):
            stem, ext = os.path.splitext(f)
            if ext.lower() in (".mp3", ".wav", ".m4a", ".ogg", ".flac") \
                    and stem.lower() == base:
                return os.path.join(d, f)
    return None


def bgm_mugon_kezuru(src, out):
    u"""曲の頭と終わりの無音を削って、くり返しのつなぎ目をなくす。

    曲は前後に無音が入っていることが多い。そのまま繰り返すと、
    1周ごとに音の切れた所ができて、いかにも「ループしている」音になる。
    つなぎ目のプツッという音を消すため、両端に 15ミリ秒だけフェードを入れる。
    削るところが見つからなければ、何もせず False を返す。
    """
    import wave, struct
    try:
        w = wave.open(src, "rb")
        sr, n = w.getframerate(), w.getnframes()
        d = w.readframes(n)
        w.close()
        v = struct.unpack("<%dh" % (len(d) // 2), d)
    except Exception:
        return False
    if not v:
        return False
    blk = max(1, int(sr * 0.02))          # 20ミリ秒ずつ見る
    lv = []
    for i in range(0, len(v) - blk, blk):
        s = v[i:i + blk]
        lv.append(max(abs(x) for x in s))
    if not lv:
        return False
    th = max(lv) * 0.02                   # いちばん大きい所の 2% 未満は無音とみなす
    atama = 0
    while atama < len(lv) and lv[atama] < th:
        atama += 1
    siri = len(lv) - 1
    while siri > atama and lv[siri] < th:
        siri -= 1
    if atama >= siri:
        return False
    a, b = atama * blk, min(len(v), (siri + 1) * blk)
    if a == 0 and b >= len(v) - blk:
        return False                      # 削るところがない
    cut = list(v[a:b])
    f = min(int(sr * 0.015), len(cut) // 4)   # つなぎ目のプツッ消し
    for i in range(f):
        g = i / float(f)
        cut[i] = int(cut[i] * g)
        cut[-1 - i] = int(cut[-1 - i] * g)
    o = wave.open(out, "wb")
    o.setnchannels(1)
    o.setsampwidth(2)
    o.setframerate(sr)
    o.writeframes(struct.pack("<%dh" % len(cut), *cut))
    o.close()
    say(u"  BGM: 前後の無音 %.2f秒を削りました (%.1f秒 → %.1f秒)"
        % ((len(v) - len(cut)) / float(sr), len(v) / float(sr),
           len(cut) / float(sr)))
    return True


def bgm_tsunagu(src, total, out, kasane=2.0):
    u"""曲を、動画の長さになるまで重ねながらつなぐ。

    ただ繰り返すと、1周ごとに曲の終わりの余韻と頭がぶつかって
    音が引っこむ所ができる。終わりの数秒と次の頭の数秒を
    重ねて入れかえる（クロスフェード）と、切れ目が分からなくなる。

    ４分の１円の形で重ねるので、重ねている間も音の大きさが変わらない。
    """
    import wave, array, math
    try:
        w = wave.open(src, "rb")
        sr = w.getframerate()
        d = w.readframes(w.getnframes())
        w.close()
        v = array.array("h")
        v.frombytes(d)
        if sys.byteorder == "big":
            v.byteswap()
    except Exception:
        return False
    hitsuyou = int(round(total * sr))
    if len(v) < sr or hitsuyou <= 0:
        return False
    if len(v) >= hitsuyou:
        buf = v[:hitsuyou]
    else:
        kas = max(1, min(int(kasane * sr), len(v) // 3))
        tbl = [(math.cos(i / float(kas) * math.pi / 2),
                math.sin(i / float(kas) * math.pi / 2)) for i in range(kas)]
        buf = array.array("h", v)
        mawari = 0
        while len(buf) < hitsuyou and mawari < 10000:
            moto = len(buf) - kas
            for i in range(kas):
                a, b = tbl[i]
                x = int(buf[moto + i] * a + v[i] * b)
                buf[moto + i] = -32768 if x < -32768 else (32767 if x > 32767 else x)
            buf.extend(v[kas:])
            mawari += 1
        buf = buf[:hitsuyou]
        say(u"  BGM: %.1f秒の曲を %.1f秒ずつ重ねて %d回つなぎました"
            % (len(v) / float(sr), kas / float(sr), mawari))
    if len(buf) < hitsuyou:
        buf.extend(array.array("h", [0]) * (hitsuyou - len(buf)))
    try:
        if sys.byteorder == "big":
            buf.byteswap()
        o = wave.open(out, "wb")
        o.setnchannels(1)
        o.setsampwidth(2)
        o.setframerate(sr)
        o.writeframes(buf.tobytes())
        o.close()
    except Exception:
        return False
    return True


def bgm_wav_ready(name, vol, total, owari, fade, work, src=None, out_name=u"bgm.wav",
                  fade_in=None, fade_out=None, tag=u""):
    u"""BGM を、動画の長さちょうどの 44100Hz・モノラルの wav にする。

    足りなければ繰り返し、長すぎれば切る。頭と終わりはフェードする。
    total … この長さの wav を作る（動画と声の長い方）
    owari … フェードアウトが終わる時刻（動画と声の短い方＝実際の終わり）
    """
    if src is None:
        src = bgm_sagasu(name)
    if src is None:
        if name and name not in (u"なし", u"無し"):
            say(u"BGM のファイルが見つかりません: %s" % name)
            say(u"  BGM フォルダに入れて、演出.txt の BGM 行に名前を書いてください。")
        return None
    # いったん素の wav にしてから、前後の無音を削り、重ねてつなぐ
    moto = os.path.join(work, "bgm_moto%s.wav" % tag)
    run([need("ffmpeg"), "-y", "-loglevel", "error", "-i", src,
         "-ar", "44100", "-ac", "1", moto])
    tane = os.path.join(work, "bgm_tane%s.wav" % tag)
    tane = tane if bgm_mugon_kezuru(moto, tane) else moto
    tsugi = os.path.join(work, "bgm_tsugi%s.wav" % tag)
    tane = tsugi if bgm_tsunagu(tane, total, tsugi) else tane

    fi = fade if fade_in is None else fade_in
    fo = fade if fade_out is None else fade_out
    fi = max(0.0, min(fi, owari / 3.0))
    fo = max(0.0, min(fo, owari / 3.0))
    af = [u"volume=%.3f" % vol]
    if fi > 0.01:
        af.append(u"afade=t=in:st=0:d=%.3f" % fi)
    if fo > 0.01:
        af.append(u"afade=t=out:st=%.3f:d=%.3f" % (max(0.0, owari - fo), fo))
    out = os.path.join(work, out_name)
    cmd = [need("ffmpeg"), "-y", "-loglevel", "error"]
    if tane != tsugi:
        cmd += ["-stream_loop", "-1"]      # つなぎに失敗したときの逃げ道
    cmd += ["-i", tane, "-af", u",".join(af), "-t", "%.3f" % total,
            "-ar", "44100", "-ac", "1", out]
    run(cmd)
    return out


def wav_frames(path):
    u"""wav のサンプル数を、ffprobe に頼らず正確に数える。"""
    import wave
    try:
        w = wave.open(path, "rb")
        n = w.getnframes()
        w.close()
        return n
    except Exception:
        return 0


# ■ おすすめ紹介の回は、作品ごとに曲を替える（2026-11-17・本人の指定）
#
#   > C:\Youtube動画\おすすめアニメ\BGM　あと、使用するBGMはこちらから使用し、
#   > 作品ごとに音楽は別のものを使うようにしてください。
#
#   はじめに・作品の章ひとつずつ・おわりに を1区切りにして、BGM フォルダの曲を1曲ずつ当てる。
#   区切りは右上の章タイトルと同じ時刻（chapter_spans）＝作品の頭の1文から。
#   となりの曲とは BGM_KASANE 秒だけ重ねて入れかえる（前を下げながら次を上げる）。
#   曲の並びは動画の名前で決まった混ぜ方にする（作り直しても同じ曲・動画ごとには違う並び）。
#   曲ごとの大きさの差は、まんなかの大きさにそろえる（急に大きく・小さくならないように）。
#   置き場所は 置き場所.txt の「BGM」→ 無ければ画像フォルダの隣の「BGM」。
#   曲が1つも無ければ、今までどおり 演出.txt の1曲を流す。
BGM_EXTS = (u".mp3", u".wav", u".m4a", u".ogg", u".flac")
BGM_KASANE = 1.2
BGM_OOKISA = []     # 区切りごとの (章, 曲, 測った耳の大きさ LUFS, かけた倍率)


def bgm_folder(images_dir, sitei=None):
    u"""作品ごとの曲を探すフォルダと、その中の曲。戻り値 (フォルダ, [曲名])。"""
    cands = []
    if sitei:
        cands.append(sitei)
    try:
        v = 置き場所.yomu().get(u"BGM")
        if v:
            cands.append(v)
    except Exception:
        pass
    if images_dir:
        oya = os.path.dirname(os.path.abspath(images_dir))
        cands.append(os.path.join(oya, u"BGM"))
        # 「02_BGM」のように番号の付いたフォルダ（2026-11-18・本人がフォルダを整理した）
        try:
            for f in sorted(os.listdir(oya)):
                if f.upper().endswith(u"BGM") and os.path.isdir(os.path.join(oya, f)):
                    cands.append(os.path.join(oya, f))
        except Exception:
            pass
    for d in cands:
        if d and os.path.isdir(d):
            fs = sorted([f for f in os.listdir(d)
                         if os.path.splitext(f)[1].lower() in BGM_EXTS], key=natkey)
            if fs:
                return d, fs
    return (cands[-1] if cands else None), []


def bgm_wariate(spans, kyoku, tane_mojiretsu):
    u"""区切りごとに曲を当てる。となりが同じ曲にならないようにする。

    戻り値 [(始まり, 終わり, 章の名前, 曲名)]。
    """
    import random
    narabi = list(kyoku)
    random.Random(tane_mojiretsu).shuffle(narabi)
    out = []
    for i, (st, en, ti) in enumerate(spans):
        k = narabi[i % len(narabi)]
        if out and len(narabi) > 1 and k == out[-1][3]:
            k = narabi[(i + 1) % len(narabi)]
        out.append((st, en, ti, k))
    return out


# ■ 作品ごとの曲の大きさは、**耳の大きさ（LUFS）**で、**実際に流れる部分**を、**同じ基準**にそろえる
#   （2026-11-19・本人の指定「作品全てのBGMの音の大きさを同じ基準で同列になるように調整して」）
#
#   前は ①曲まるごとの**音の平均の強さ（volumedetect の dB）**を測り ②**まんなかの曲**に合わせ
#   ③直す幅を **0.5〜2倍（±6dB）で止めて**いた。①は耳の大きさと違う（低い音・高い音で聞こえ方が違う）、
#   ③は 6dB より差のある曲が差のまま残る。しかも実際に流れるのは曲の頭の 40〜50秒なので、
#   前奏が静かな曲は、まるごとで測ると合っていても、流れる所は小さく聞こえる。
#   いまは区切りごとに流れる部分（無音を削り・つなぎ・長さを切った wav）を作ってから、
#   EBU R128 の耳の大きさ（ffmpeg の ebur128）で測り、全部を BGM_LUFS にそろえてから音量をかける。
#   基準は -14 LUFS（配信でよく使う大きさ。BGM の曲はだいたいこの近くで作られているので、
#   全体の大きさは前とあまり変わらない）。全体を上げ下げするのは 演出.txt の BGM の音量のほう。
BGM_LUFS = -14.0


def bgm_lufs(path):
    u"""wav の (耳の大きさ LUFS, いちばん高い山 dBFS)。EBU R128（ffmpeg の ebur128）。
    測れなければ (None, None)。山が読めなければ (LUFS, None)。"""
    for af in (u"ebur128=framelog=quiet:peak=sample", u"ebur128=peak=sample", u"ebur128"):
        r = subprocess.run([need("ffmpeg"), "-hide_banner", "-nostats", "-i", path,
                            "-af", af, "-f", "null", "-"],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        t = r.stdout.decode("utf-8", "replace")
        i = t.rfind(u"Integrated loudness")
        m = re.search(r"I:\s*(-?[0-9.]+) LUFS", t[i:]) if i >= 0 else None
        if m:
            p = re.search(r"Peak:\s*(-?[0-9.]+|-inf) dBFS", t[i:])
            pk = float(p.group(1)) if (p and p.group(1) != u"-inf") else None
            return float(m.group(1)), pk
    return None, None


def bgm_ookisa(path):
    u"""曲の平均の大きさ（dB）。ffmpeg の volumedetect で測る。測れなければ None。"""
    r = subprocess.run([need("ffmpeg"), "-hide_banner", "-nostats", "-i", path,
                        "-af", "volumedetect", "-f", "null", "-"],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    m = re.search(r"mean_volume:\s*(-?[0-9.]+) dB", r.stdout.decode("utf-8", "replace"))
    return float(m.group(1)) if m else None


def bgm_sakuhin_goto(spans, folder, kyoku, vol, total, owari, fade, work, tane_mojiretsu):
    u"""作品ごとに曲を替えた BGM を、動画の長さちょうどの wav にする。

    戻り値 (wav の道, [(始まり, 終わり, 章, 曲)])。作れなければ (None, [])。
    """
    if not spans or not kyoku:
        return None, []
    wari = bgm_wariate(spans, kyoku, tane_mojiretsu)
    # 曲ごとの大きさは、流れる部分を作ってから耳の大きさで測ってそろえる（上の BGM_LUFS の注記）
    kumi = []
    del BGM_OOKISA[:]
    for n, (st, en, ti, k) in enumerate(wari):
        saigo = (n == len(wari) - 1)
        nagasa = (total - st) if saigo else (en - st + BGM_KASANE)
        owari_k = (owari - st) if saigo else nagasa
        if nagasa <= 0.2 or owari_k <= 0.2:
            continue
        # 音量 1.0 で流れる部分を作り、耳の大きさを測ってから、重ねるときに倍率をかける
        w = bgm_wav_ready(k, 1.0, nagasa, owari_k, fade, work,
                          src=os.path.join(folder, k), out_name=u"bgm_k%02d.wav" % n,
                          fade_in=(fade if n == 0 else BGM_KASANE),
                          fade_out=(fade if saigo else BGM_KASANE), tag=u"_k%02d" % n)
        if not w:
            continue
        L, pk = bgm_lufs(w)
        bai = 1.0
        if L is not None and L > -70.0:
            bai = 10 ** ((BGM_LUFS - L) / 20.0)
            # 音が割れない所まで（いちばん高い山 × 倍率 × 音量 が 0.98 を超えない）。
            # 山が読めないときは、山が 1 まであるものとして止める
            yama = 10 ** (pk / 20.0) if pk is not None else 1.0
            bai = max(0.05, min(bai, 0.98 / max(1e-4, yama * vol)))
        kumi.append((st, w, vol * bai))
        BGM_OOKISA.append((ti, k, L, bai))
    if not kumi:
        return None, []
    out = os.path.join(work, u"bgm.wav")
    cmd = [need("ffmpeg"), "-y", "-loglevel", "error"]
    for (_st, w, _v) in kumi:
        cmd += ["-i", w]
    fil = []
    for n, (st, _w, v) in enumerate(kumi):
        ms = int(round(st * 1000))
        fil.append(u"[%d:a]volume=%.5f,adelay=%d|%d,apad[b%d]" % (n, v, ms, ms, n))
    fil.append(u"".join(u"[b%d]" % n for n in range(len(kumi)))
               + u"amix=inputs=%d:normalize=0:duration=longest[o]" % len(kumi))
    cmd += ["-filter_complex", u";".join(fil), "-map", "[o]", "-t", "%.3f" % total,
            "-ar", "44100", "-ac", "1", out]
    run(cmd)
    return out, wari


# ■ おすすめ紹介の回は、頭にオープニングを付ける（2026-11-18・本人の指定）
#
#   > C:\Youtube動画\03_おすすめアニメ動画\04_オープニング　このオープニングは動画生成の際に、
#   > すべての動画において最初にこちらのフォルダに入った、「1」という動画を使用してください。
#
#   本編を書き出したあとで、オープニングの「1」を本編と同じ大きさ・コマ数・音の形式に作り直し、
#   頭につなぐ（同じ形にしてから、作り直さずにつなぐ。つなげなければ両方まとめて作り直す）。
#   一覧.txt の時刻は**本編のまま**（ずれ実測.py が merged.wav と突き合わせるため）。
#   オープニングの秒数を その他/_オープニング秒.txt に置き、説明文.py が目次の時刻に足す。
OP_EXTS = (u".mp4", u".mov", u".m4v", u".mkv", u".avi", u".webm", u".wmv")
OP_HIKAE = u"_オープニング秒.txt"


def opening_sagasu(images_dir, sitei=None):
    u"""オープニングの「1」の動画。戻り値 (フォルダ, 動画の道)。無ければ (フォルダ, None)。"""
    cands = []
    if sitei:
        cands.append(sitei)
    try:
        v = 置き場所.yomu().get(u"オープニング")
        if v:
            cands.append(v)
    except Exception:
        pass
    if images_dir:
        oya = os.path.dirname(os.path.abspath(images_dir))
        try:
            for f in sorted(os.listdir(oya)):
                if u"オープニング" in f and os.path.isdir(os.path.join(oya, f)):
                    cands.append(os.path.join(oya, f))
        except Exception:
            pass
    for d in cands:
        if d and os.path.isdir(d):
            for f in sorted(os.listdir(d)):
                st, ext = os.path.splitext(f)
                if st.strip() in (u"1", u"１") and ext.lower() in OP_EXTS:
                    return d, os.path.join(d, f)
            return d, None
    return (cands[0] if cands else None), None


def wav_katachi(path):
    u"""wav の (サンプリング周波数, チャンネル数)。読めなければ (44100, 2)。"""
    import wave
    try:
        w = wave.open(path, "rb")
        r = (w.getframerate(), w.getnchannels())
        w.close()
        return r
    except Exception:
        return (44100, 2)


def oto_aru(path):
    u"""その動画に音が入っているか（ffmpeg に聞く）。"""
    r = subprocess.run([need("ffmpeg"), "-hide_banner", "-i", path],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return u"Audio:" in r.stdout.decode("utf-8", "replace")


def douga_nagasa(path):
    u"""動画の長さ（秒）。ffmpeg の Duration を読む。読めなければ 0。"""
    r = subprocess.run([need("ffmpeg"), "-hide_banner", "-i", path],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    m = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", r.stdout.decode("utf-8", "replace"))
    return (int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))) if m else 0.0


def opening_tsunagi(mi):
    u"""オープニングから本編へのつなぎ（見た目.txt）。(色, 片側の秒数) か None（なし）。"""
    iro = (mi.get(u"オープニングのつなぎ", u"白") or u"").strip()
    if iro in (u"なし", u"無し", u"0", u"いいえ"):
        return None
    try:
        d = float(mi.get(u"オープニングのつなぎの秒数", 0.5))
    except Exception:
        d = 0.5
    d = max(0.1, min(1.5, d))
    return ((u"black" if iro in (u"黒", u"くろ", u"暗転") else u"white"), d)


def opening_tsukeru(honpen, op, w, h, fps, crf, preset, oto_wav, work, tsunagi=None):
    u"""honpen（本編の mp4）の頭に op をつないだ mp4 を作る。戻り値 (道, オープニングの秒) か (None, 0)。

    tsunagi = (色, 秒数) なら、オープニングの終わりをその色へ消す（音も同じ秒数で小さく）。
    本編の頭がその色から出てくるのは、本編の書き出しのほうで入れてある（白いフラッシュ）。
    """
    ar, ac = wav_katachi(oto_wav)
    op_mp4 = os.path.join(work, u"op.mp4")
    vf = (u"scale=%d:%d:force_original_aspect_ratio=decrease,pad=%d:%d:(ow-iw)/2:(oh-ih)/2,"
          u"setsar=1,fps=%d,format=yuv420p" % (w, h, w, h, fps))
    af = []
    if tsunagi:
        _dur = douga_nagasa(op)
        if _dur > tsunagi[1] + 0.2:
            # 色つきの fade は yuv444p で出てくる。本編（yuv420p）とそのままつなげるよう yuv420p に戻す
            vf += (u",fade=t=out:st=%.3f:d=%.2f:color=%s,format=yuv420p"
                   % (_dur - tsunagi[1], tsunagi[1], tsunagi[0]))
            af = ["-af", u"afade=t=out:st=%.3f:d=%.2f" % (_dur - tsunagi[1], tsunagi[1])]
    cmd = [need("ffmpeg"), "-y", "-loglevel", "error", "-i", op]
    if oto_aru(op):
        amap = ["-map", "0:v:0", "-map", "0:a:0"] + af
    else:
        cmd += ["-f", "lavfi", "-i", "anullsrc=r=%d:cl=%s" % (ar, u"mono" if ac == 1 else u"stereo")]
        amap = ["-map", "0:v:0", "-map", "1:a:0", "-shortest"]
    cmd += amap + ["-vf", vf, "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
                   "-c:a", "aac", "-b:a", "192k", "-ar", str(ar), "-ac", str(ac),
                   "-movflags", "+faststart", op_mp4]
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if r.returncode != 0 or not os.path.exists(op_mp4):
        say(r.stdout.decode("utf-8", "replace")[-1500:])
        return None, 0.0
    op_byou = douga_nagasa(op_mp4)
    out = os.path.join(work, u"op_honpen.mp4")
    lst = os.path.join(work, u"op_list.txt")
    io.open(lst, "w", encoding="utf-8").write(
        u"file '%s'\nfile '%s'\n" % (op_mp4.replace(u"\\", u"/").replace(u"'", u"'\\''"),
                                      os.path.abspath(honpen).replace(u"\\", u"/").replace(u"'", u"'\\''")))
    r = subprocess.run([need("ffmpeg"), "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
                        "-i", lst, "-c", "copy", "-movflags", "+faststart", out],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    hon_byou = douga_nagasa(honpen)
    if r.returncode != 0 or abs(douga_nagasa(out) - (op_byou + hon_byou)) > 1.0:
        # 形が合わずにつなげなかった。両方まとめて作り直す（時間はかかるが確か）
        say(u"  オープニングをそのままつなげなかったので、まとめて書き出し直します（数分かかります）…")
        r = subprocess.run([need("ffmpeg"), "-y", "-loglevel", "error", "-i", op_mp4, "-i", honpen,
                            "-filter_complex",
                            u"[0:v][0:a][1:v][1:a]concat=n=2:v=1:a=1[v][a]",
                            "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", preset,
                            "-crf", str(crf), "-c:a", "aac", "-b:a", "192k",
                            "-movflags", "+faststart", out],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if r.returncode != 0:
            say(r.stdout.decode("utf-8", "replace")[-1500:])
            return None, 0.0
    return out, op_byou


def bgm_hikaeme(bgm, koe, total, work):
    u"""声が出ている間だけ BGM を自動で下げる（ダッキング）。

    声を鍵にして BGM を圧縮する。
    sidechaincompress は終わりを 0.5秒ほど削ってしまうので、
    apad と -t で元の長さぴったりに戻す。
    うまくいかない ffmpeg もあるので、失敗したら元の BGM をそのまま返す
    （音量が一定になるだけで、ずれなどの害はない）。
    """
    out = os.path.join(work, "bgm_duck.wav")
    ok = run_soft([
        need("ffmpeg"), "-y", "-loglevel", "error", "-i", bgm, "-i", koe,
        "-filter_complex",
        "[0:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=mono[m];"
        "[1:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=mono,"
        "apad[k];"
        "[m][k]sidechaincompress="
        "threshold=0.02:ratio=6:attack=15:release=350:level_sc=1,"
        "apad[a]",
        "-map", "[a]", "-t", "%.3f" % total,
        "-ar", "44100", "-ac", "1", out])
    moto = wav_frames(bgm)
    if not ok or wav_frames(out) < moto - 2:
        say(u"  BGM控えめ は使えませんでした。音量そのままで入れます。")
        return bgm
    return out


_NUKI_SESSION = [None]      # rembg は読み込みが重いので1回だけ作る


def nuki_dekiru():
    u"""背景を消す道具(rembg)が使えるか。1回だけ調べる。"""
    if _NUKI_SESSION[0] is None:
        try:
            from rembg import new_session
            # isnet-anime は、アニメの絵のために作られたもの。
            # 既定の u2net は実写向けで、アニメだと髪や服がごっそり欠ける。
            _NUKI_SESSION[0] = new_session("isnet-anime")
        except Exception as e:
            _NUKI_SESSION[0] = False
            say(u"  背景を消す道具(rembg)が入っていません: %s" % e)
            say(u"  章カードは、絵をそのまま切り取って使います。")
            say(u"  キャラだけにしたいときは  pip install rembg onnxruntime  を"
                u"実行してください(初回だけ176MBの読み込みがあります)。")
    return _NUKI_SESSION[0] or None


def kyara_nuku(moto, out, yoyuu=0.04, shikii=48):
    u"""絵から背景を消して、キャラだけの PNG にする。

    消したあと、中身のある所だけに切りつめる(余白を落とす)。
    切りつめないと、元の絵のまん中に小さくキャラが乗っただけになり、
    半分に置いても小さくしか見えません。

    ■ 透明かどうかは、必ず「透明の層(アルファ)」だけで見ること

    最初 Image.getbbox() で囲みを取っていたら、1枚も抜けていないのに
    「画面いっぱい残っている」と出ました。getbbox() は色の層も見るので、
    透明でも色が入っていれば囲みに入ってしまいます。
    透明の層を取り出し、しきい値で白黒にしてから囲みを取ります。

    うまく抜けなかったとき(ほとんど透明・ほとんど不透明)は None を返し、
    呼んだ側が元の絵をそのまま使います。背景が複雑な絵や、
    キャラが写っていない風景の絵がこれに当たります。
    """
    sess = nuki_dekiru()
    if not sess:
        return None
    try:
        from rembg import remove
        from PIL import Image
        im = Image.open(moto).convert("RGBA")
        cut = remove(im, session=sess)
        alpha = cut.split()[3]
        mask = alpha.point(lambda v: 255 if v >= shikii else 0)
        bbox = mask.getbbox()
        if not bbox:
            return None                       # 何も残らなかった
        w0, h0 = cut.size
        nokori = sum(mask.histogram()[128:]) / float(w0 * h0)
        if nokori < 0.02:
            return None                       # 抜きすぎ(キャラが消えた)
        if nokori > 0.92:
            return None                       # 何も抜けていない
        yx = int((bbox[2] - bbox[0]) * yoyuu)
        yy = int((bbox[3] - bbox[1]) * yoyuu)
        cut = cut.crop((max(0, bbox[0] - yx), max(0, bbox[1] - yy),
                        min(w0, bbox[2] + yx), min(h0, bbox[3] + yy)))
        cut.save(out)
        return out
    except Exception as e:
        say(u"  背景を消せませんでした(%s): %s" % (os.path.basename(moto), e))
        return None


def setsumei(cat, k):
    u"""画像カタログの説明を、かならず1本の文字列で返す。

    ■ ここは一度まちがえた

    カタログの中身は「ルーデウス 茶髪 洞窟」という**文字列**なのに、
    配列のつもりで u" ".join() していた。文字列を join すると
    「ル ー デ ウ ス   茶 髪」と1文字ずつ離れてしまい、
    「ルーデウス」で探しても**一度も一致しなかった**。
    黙って当たらないだけなので、動いているように見えていた。
    """
    v = (cat or {}).get(k)
    if not v:
        return u""
    return v if isinstance(v, basestring if str is bytes else str) \
        else u" ".join(v)


def shou_no_kotoba(title, cat):
    u"""章の名前から、絵の説明と突き合わせる言葉を取り出す。

    **カタログに実際に出てくる言葉だけ**を返す。
    思いつきの言葉を足すと、どの絵にも当たらないまま
    「当たらなかった」ことにも気づけないので、在る語だけに絞る。

        「助言② / ウェンポートの路地裏」 → 路地裏・街 など
        「助言③ / ラノア魔法大学へ行け」 → ラノア・魔法 など
        「まとめ」「はじめに」           → なし（ひらがなだけ）

    ひらがなだけの語（「なぜ」「まとめ」「ところ」）は外す。
    どの章にも当たってしまい、目印にならないため。
    """
    if not cat or not title:
        return []
    goi = set()
    for d in cat.values():
        for x in (d or u"").split():
            goi.add(x)
    t = title.replace(u"/", u" ").replace(u"・", u" ")
    out = []
    for k in goi:
        if len(k) < 2 or k not in t:
            continue
        # ひらがなだけの語は、目印にならないので使わない
        if all(u"\u3040" <= c <= u"\u309f" for c in k):
            continue
        out.append(k)
    # 長い語のほうが効く（「魔法大学」>「魔法」）
    out.sort(key=lambda k: -len(k))
    return out[:6]


def card_no_e(rows, hajime, owari, title, cat):
    u"""章カードに使う絵を、その章の中から選ぶ。

    本人の指定は「適したものをあなたが見つけ、背景を切り取ってキャラだけに」。
    章の先頭の絵をそのまま使うと、風景や文字だけの絵が来ることがあり、
    背景を消したら何も残りません。

    その章で使っている絵の中から、
      ・章の名前に出てくる人が写っている絵       …いちばん強い
      ・誰かが写っている絵                      …次
      ・「アップ」と書かれている絵               …さらに足す
      ・「使用不可」「クレジット」「実写」は外す
    で選びます。カタログに説明が無ければ、今までどおり先頭の絵。
    """
    # ■ 章の名前の「人以外の言葉」も見る（2026-10-18・本人の指摘）
    #
    # > 章の切り替わりの画像の出来が悪いです。
    # > 文字の横にある画像は、もう少し章と関連性の強いものを選んでください
    #
    # 見たら、**人の名前しか見ていなかった。**
    # ところが本人の章は、人ではなく場所や出来事が主である。
    #
    #   はじめに / ヒトガミの目的 / なぜ直接殺さないのか /
    #   助言② ウェンポートの路地裏 / 助言③ ラノア魔法大学へ行け /
    #   助言④ ベガリットに行くな / 老デウスの世界線でも / まとめ
    #
    # 12章のうち、人の名前が入っているのは4章だけ。
    # 残り8章は「誰かが写っている絵」＋「アップ」＋「章の頭」の
    # 3つしか手がかりが無く、**ほぼ章の頭の絵がそのまま出ていた。**
    # 「路地裏」「ラノア」「魔法」はカタログに在るのに、見ていなかった。
    #
    # なので、章の名前から言葉を取り出して、絵の説明と突き合わせる。
    # カタログに在る言葉だけを使うので、空振りしても悪さはしない。
    # ■ 作品の頭は公式画像（本人の指定・2026-11-10）
    #
    # 20選の章カードは「最初にご紹介する作品は、○○、制作は○○。」の
    # ところに出る。本人の指定では**そこだけは公式画像**なので、
    # 章の頭で公式画像を使っているなら、カードもそれにそろえる。
    # カタログの点数では選べません（公式画像に説明は付いていない）。
    for i in range(hajime, min(owari, hajime + 3)):
        if wa_koushiki(rows[i][1]):
            return rows[i][1]
    kotoba = shou_no_kotoba(title, cat)
    namae = [c for c in uniq(CHARACTERS) if c in title]
    best, bscore = None, -1
    for i in range(hajime, owari):
        img = rows[i][1]
        if not img or img.startswith(u"@@"):
            continue
        w = setsumei(cat, img)
        if not w:
            if best is None:
                best = img
            continue
        if any(x in w for x in (u"使用不可", u"クレジット", u"実写", u"テロップ")):
            continue
        sc = 0
        if namae and any(c in w for c in namae):
            sc += 6
        elif any(c in w for c in uniq(CHARACTERS)):
            sc += 3
        # 章の名前の言葉が写っているほど、その章らしい絵。
        # 人の名前（+6）より軽く、けれど「章の頭」（+1）よりはずっと重く。
        atatta = [k for k in kotoba if k in w]
        sc += 4 * min(2, len(atatta))
        if u"アップ" in w:
            sc += 2
        if u"二人" in w or u"三人" in w:
            sc -= 1                      # 1人のほうが切り抜きが映える
        if i == hajime:
            sc += 1                      # 迷ったら章の頭
        if sc > bscore:
            best, bscore = img, sc
    return best or rows[hajime][1]


def make_card(moto, out, w, h, iro, hidari, nuki=True):
    u"""章タイトルのカードを作る。

    本人の指定:
      「適した画像を見つけ、背景だけを切り取ってキャラだけの画像を作り、
        そのキャラだけの画像を半分に、背景は全て黒、
        もう半分には太字で章のタイトル」

    なので
      ・左半分 … キャラだけ(背景を消したもの)を、はみ出さない大きさで真ん中に
      ・全体   … 黒(章タイトルの色。既定 000000)
      ・右半分 … 文字。ここでは焼かず、字幕(libass)で太字で書く
                 （ffmpeg の drawtext だと Windows のフォントの場所を
                   決め打ちすることになり、見た目.txt の指定が効かない）

    背景が消せなかったときは、今までどおり絵をそのまま切り取って左に置く。
    キャラが写っていない風景の絵では、そのほうが見られるため。
    """
    lw = int(round(w * hidari))
    lw -= lw % 2
    rw = w - lw

    kyara = None
    if nuki:
        kyara = kyara_nuku(moto, os.path.splitext(out)[0] + u"_キャラ.png")

    if kyara:
        # 左半分の中に収める。縦も横もはみ出さない大きさで、真ん中に置く。
        yohaku = 0.90
        s = (u"color=c=0x%s:s=%dx%d[bg];"
             u"[0:v]scale=%d:%d:force_original_aspect_ratio=decrease[k];"
             u"[bg][k]overlay=x=(%d-overlay_w)/2:y=(%d-overlay_h)/2,"
             u"format=yuv420p[v]"
             % (iro, w, h, int(lw * yohaku), int(h * yohaku), lw, h))
        run([need("ffmpeg"), "-y", "-loglevel", "error",
             "-loop", "1", "-i", kyara,
             "-filter_complex", s, "-map", "[v]", "-frames:v", "1", out])
        try:
            os.remove(kyara)
        except OSError:
            pass
        return out, True

    s = (u"[0:v]scale=%d:%d:force_original_aspect_ratio=increase,"
         u"crop=%d:%d,setsar=1[L];"
         u"color=c=0x%s:s=%dx%d[R];"
         u"[L][R]hstack=inputs=2,format=yuv420p[v]"
         % (lw, h, lw, h, iro, rw, h))
    run([need("ffmpeg"), "-y", "-loglevel", "error", "-loop", "1", "-i", moto,
         "-filter_complex", s, "-map", "[v]", "-frames:v", "1", out])
    return out, False


def fx_filter(fx, dur):
    u"""エフェクトの種類から ffmpeg のフィルタを組む。

    どれも断片の長さを変えない作りにしてある。
    xfade のように重ねると全体が縮み、音とずれてしまうため。
    戻り値 (前の絵が要るか, filter_complex の文字列)
    """
    d = max(0.02, dur)
    if fx == u"暗転":
        return False, "[0:v]fade=t=in:st=0:d=%.3f,format=yuv420p[v]" % d
    if fx == u"はさみ":
        return True, ("[1:v]format=yuva420p[p];"
                      "[0:v][p]overlay=x='-(w*t/%.3f)':eof_action=pass,"
                      "format=yuv420p[v]" % d)
    if fx == u"ページめくり":
        return True, ("[0:v]format=yuva420p[n];"
                      "[1:v][n]overlay=x='if(lt(t,%.3f), W-(W*t/%.3f), 0)':"
                      "eof_action=pass,format=yuv420p[v]" % (d, d))
    if fx == u"溶ける":
        return True, ("[1:v]format=yuva420p,fade=t=out:st=0:d=%.3f:alpha=1[f];"
                      "[0:v][f]overlay,format=yuv420p[v]" % d)
    return False, None


def load_person_rules(path):
    """人物ルール.txt を読む。  名前 <タブ> 必要なタグ"""
    out = []
    if not os.path.exists(path):
        return out
    for line in io.open(path, encoding="utf-8-sig", errors="replace").read() \
            .replace("\r\n", "\n").split("\n"):
        s = line.strip()
        if not s or s.startswith(u"#") or u"\t" not in s:
            continue
        name, cond = s.split(u"\t", 1)
        name = name.strip()
        if name == u"代わり":
            continue          # 「絵の無い人の代わり」の行。人物ルールではない
        # 頭に - を付けると「その名前を取り消す」規則になる。
        # カタログに書き込まれてしまった誤りを、見直さずに消すため。
        kesu = name.startswith(u"-")
        if kesu:
            name = name[1:].strip()
        need, deny, anyof = [], [], []
        for w in cond.split():
            if w.startswith(u"!"):
                deny.append(w[1:])
            elif u"|" in w:
                anyof.append([x for x in w.split(u"|") if x])
            else:
                need.append(w)
        if name and (need or anyof):
            out.append((name, need, deny, anyof, kesu))
    return out


# 「二人なのに名前が1人以下」の知らせは1回だけ（カタログは3回読まれる）
TARAZU_IUTA = [False]


def apply_person_rules(tags, rules):
    """見た目のタグから人物名を足す。

    絵を見直さずに人物の判定をやり直せるようにするための仕組み。
    画像カタログ.txt には髪の色や年齢がそのまま入っているので、
    人物ルール.txt を直すだけで、1万枚の判定がやり直せる。
    """
    if not rules:
        return tags
    tsuita, keshita = 0, 0
    for k in tags:
        words = tags[k].split()
        w = set(words)
        add, rm = [], set()
        for name, need, deny, anyof, kesu in rules:
            if any(x not in w for x in need):
                continue
            if any(x in w for x in deny):
                continue
            if any(not (set(g) & w) for g in anyof):
                continue
            if kesu:
                rm.add(name)
            elif name not in w and name not in add:
                add.append(name)
        if rm:
            n0 = len(words)
            words = [x for x in words if x not in rm]
            if len(words) != n0:
                keshita += 1
            add = [x for x in add if x not in rm]
        if add:
            # 同じ絵に何人も付くと絞り込めないので、**写っている人数まで**。
            #
            # ■ 「先頭2人まで」だと ルーデウス が黙って落ちていた（2026-10-27）
            #
            # 人物ルール.txt は「見分けやすい人」を上に置いてあるので、
            # ルーデウス は17番目 ──
            # **髪の色だけで当たる規則の中ではいちばん後ろ**。
            # 2人目の髪の色が入ると当たる規則が増えるので、
            #
            #   大勢 茶髪 青髪 紫髪 大人
            #     → ザノバ(紫髪 大人)・ロキシー(青髪) で枠が埋まり、
            #       **台本でいちばん名前が出る ルーデウス が入らない。**
            #
            # 大勢の絵は3人まで入れる。
            # 二人の絵は2人のままで正しい（**ゆるめない**）。
            ue = 3 if u"大勢" in w else 2
            words = add[:ue] + words
            tsuita += 1
        tags[k] = u" ".join(words)
    if tsuita:
        say(u"人物ルール: %d枚に名前を付けました" % tsuita)
    if keshita:
        say(u"人物ルール: %d枚から、合わない名前を外しました" % keshita)
    # ■ **カタログが2人目の名前を書いていない絵**を数える（2026-10-23）
    #
    # v169 の採点で「人が足りない」が 17か所 出た。数えると2種類あった。
    #
    #   **一人**の絵   9か所  → 絵の選び方の誤り（zenin_no_e で直した）
    #   **二人/大勢**  8か所  → 絵には**ちゃんと2人写っている**
    #
    # 後ろは「二人 ロキシー 青髪 長い髪 …」のように、人数は二人なのに
    # 名前が1つしか無い絵。**カタログ側の抜け**なので、絵を選び直しても
    # 直らない。直すのは 人物ルール.txt か、その絵の説明のほう。
    # **どれだけあるかを先に出す**（大きさが分からないと直し方を選べない）。
    if TARAZU_IUTA[0]:
        return tags
    try:
        namae = set(CHARACTERS) | set(r[0] for r in rules)
        iro = set(KAMI_IRO)
        kei, tarinai = 0, {}
        # ■ **足りない絵を2種類に分ける**（2026-10-27）
        #
        # 「名前が1人以下」には、直し方の違う2種類が混ざっている。
        #
        #   髪の色が1つしか書いていない → **カタログ側の抜け。**
        #                                 miru.py --二人だけ で付け直す
        #   髪の色が2つ書いてあるのに
        #   名前が1人以下               → **人物ルール.txt が追いついていない。**
        #                                 付け直しても減らない
        #
        # 分けずに1つの数で出していたので、本人の付け直し（1時間半）が
        # 効いたのかどうかが**ログから分からなかった**。
        # どの色の組で落ちているかも出す（ゆるめる規則がすぐ分かる）。
        iro_nashi, iro_ari, kumi = 0, 0, {}
        mujun = 0
        for k in tags:
            w = set((tags.get(k) or u"").split())
            if not (u"二人" in w or u"大勢" in w):
                continue
            kei += 1
            if u"一人" in w or u"人物なし" in w:
                mujun += 1      # つなげた説明どうしで人数が食いちがっている
            if len([x for x in namae if x in w]) >= 2:
                continue
            fol = k.split(u"/")[0] if u"/" in k else u"（フォルダなし）"
            tarinai[fol] = tarinai.get(fol, 0) + 1
            iro_k = sorted(x for x in iro if x in w)
            if len(iro_k) >= 2:
                iro_ari += 1
                ki = u"+".join(iro_k[:3])
                kumi[ki] = kumi.get(ki, 0) + 1
            else:
                iro_nashi += 1
        n2 = sum(tarinai.values())
        if n2:
            TARAZU_IUTA[0] = True
            say(u"カタログ: 「二人／大勢」の絵 %d枚のうち "
                u"**%d枚は名前が1人以下**です" % (kei, n2))
            say(u"  （絵には2人写っているのに、カタログが2人目を書いていません。"
                u"**絵の選び直しでは直りません。**")
            say(u"   人物ルール.txt の条件をゆるめるか、"
                u"その絵の説明を書き直すと直ります）")
            say(u"  内わけ: 髪の色が1つだけ %d枚"
                u"（miru.py --二人だけ で直る）／"
                u"2つ以上あるのに名前が1人以下 %d枚"
                u"（**人物ルール.txt を直さないと減りません**）"
                % (iro_nashi, iro_ari))
            for ki, n3 in sorted(kumi.items(), key=lambda x: -x[1])[:5]:
                say(u"      %-18s %d枚  ← この組に当たる規則がありません"
                    % (ki, n3))
            for fol, n3 in sorted(tarinai.items(), key=lambda x: -x[1])[:5]:
                say(u"      %-24s %d枚" % (fol, n3))
            if mujun:
                say(u"  （%d枚は「一人」とも書いてあります。"
                    u"付け直しで人数の答えが変わった絵です）" % mujun)
    except Exception:
        pass
    return tags


def load_catalog(path, images):
    """画像カタログ(何が写っているかの一覧)を読む。

    書式:  目印 <タブ> 説明（キャラ名・表情・場所など、空白区切りで何個でも）

    「目印」は次のどれでもよい。
      1) フォルダ付きのファイル名   無職転生 第11話/0007.jpg
      2) ファイル名だけ             0007.jpg          （重複していないとき）
      3) 名前の一部                 第11話_0007       （一致した画像すべてに付く）

    3) があるので、一覧シートで名前が「…」で切れていても、
    見えている部分（話数と連番）だけ書けば効く。
    フォルダ名だけ書けば、その話数の画像すべてにまとめて説明を付けられる。

    同じ画像に複数の行が当たったときは、説明をつなげる（打ち消さない）。
    これで「第11話 → 迷宮」のような大まかな説明と、
    1枚ごとの細かい説明を両方書ける。
    """
    tags = {}
    if not os.path.exists(path):
        return tags
    exact = set(images)          # 1万枚あるので、まず総当たりを避ける
    base = {}
    for k in images:
        base.setdefault(k.split(u"/")[-1], []).append(k)
    lines, n, miss = 0, 0, []
    for line in io.open(path, encoding="utf-8-sig", errors="replace").read().replace("\r\n", "\n").split("\n"):
        if not line.strip() or line.lstrip().startswith(u"#"):
            continue
        if u"\t" not in line:
            continue
        name, desc = line.split(u"\t", 1)
        name, desc = name.strip(), desc.strip()
        if not name or not desc:
            continue
        lines += 1
        if name in exact:
            keys = [name]
        elif len(base.get(name, [])) == 1:
            keys = [base[name][0]]
        else:
            # ここだけは総当たり。ふつうは手書きの数行しか来ない。
            keys = [k for k in images if name in k]
        if not keys:
            miss.append(name)
            continue
        for k in keys:
            if k in tags:
                tags[k] = tags[k] + u" " + desc
            else:
                tags[k] = desc
        n += 1
    if lines:
        say(u"画像カタログを読みました: %d行 → %d枚に説明がつきました" % (lines, len(tags)))
        # ■ **説明が1行も無い絵の数を言う**（2026-10-28）
        #
        # 本人の採点で、手で選んだ絵の 12か所が「絵に居るのは【誰も】」に
        # なった。ところがログは「6283枚に説明がつきました」としか言わず、
        # **絵は 6370枚ある**ので 87枚には説明が無い ── という引き算を
        # こちらが手でやらないと分からなかった。
        # 説明の無い絵はどの #指定 にも当たらないので、
        # **採点でも「誰も写っていない」になる。** 数を言う。
        _nashi = len(images) - len(tags)
        if _nashi > 0:
            say(u"  絵 %d枚のうち **%d枚には説明が1行もありません**"
                u"（どの #指定 にも当たらず、採点では「誰も写っていない」になります）"
                % (len(images), _nashi))
    if miss:
        say(u"カタログのこの目印は、フォルダの中に見つかりませんでした(%d件):" % len(miss))
        for x in miss[:20]:
            say(u"    " + x)
        if len(miss) > 20:
            say(u"    ...ほか%d件" % (len(miss) - 20))
    return apply_person_rules(tags, load_person_rules(u"人物ルール.txt"))


def key_words(text):
    """日本語の文から、手がかりになる語だけ取り出す。

    カタカナの続き(キャラ名がほぼこれ)と、漢字の続き(出来事・場所)を拾う。
    形態素解析を入れずに済ませるための、割り切った作り。
    """
    out = []
    for w in re.findall(u"[\u30a1-\u30f6\u30fc]{3,}", text):
        out.append(w)
    for w in re.findall(u"[\u4e00-\u9fff]{2,}", text):
        out.append(w)
    return out


# 台本に出てくる登場人物。話数を当てるときの、いちばん強い手がかり。
# 時刻表をどの作り方で組んだか。最後にもう一度知らせるために覚えておく。
# ログは流れてしまうので、終わりにも出さないと気づけない。
JIKOKU = [u"(まだ決まっていません)"]

# 同じ絵を何か所ぶん空けたいか。句読点ごとに絵を変えるための目安。
AVOID_WINDOW = 12

# 同じ人とみなす呼び名。老デウスは年をとったルーデウス本人なので、
# どちらの絵が出ても間違いではない。
ONAJI_HITO = {
    u"老デウス": [u"老人", u"ルーデウス"],
    u"ルーデウス": [u"老デウス", u"老人"],
    u"シルフィ": [u"シルフィエット", u"フィッツ"],
    u"シルフィエット": [u"シルフィ", u"フィッツ"],
    u"フィッツ": [u"シルフィエット", u"シルフィ"],
}

# カタログに名前が無い人を、見た目の言葉で探すための逃げ道。
#
# ■ ここに無い名前は、#指定しても1枚も当たらない（2026-10-06）
#
# ゼニスとノルンは、人物ルール.txt にも ここにも 無かった。
# なのに タグ一覧.txt には「使ってよい言葉」として載っていたので、
# **#ゼニス は 16か所で一度も当たらないまま、検査は ○ を出していた。**
# 画像プランが後ろに #金髪 大人 穏やか を並べていたので
# 絵は出ていたが、#ゼニス は死に札だった。
#
# 下の2つで使う言葉は、画像プランがすでに逃げ道として書いていたものと同じ。
# こちらで新しく見た目を決めたわけではない。
MITAME = {
    u"アリエル": [u"金髪 大人"],
    u"ギレーヌ": [u"緑髪 獣耳", u"獣耳"],
    u"ルーク": [u"金髪 大人"],
    u"ジュリ": [u"子供"],
    u"ギンガ": [u"鎧 大人"],
    u"ゼニス": [u"金髪 大人 穏やか", u"金髪 大人"],
    u"ノルン": [u"茶髪 子供", u"茶髪 少年少女"],
}


CHARACTERS = [
    u"ルーデウス", u"ロキシー", u"エリス", u"シルフィエット", u"シルフィ",
    u"フィッツ", u"パウロ", u"ゼニス", u"リーリャ", u"アイシャ", u"ノルン",
    u"ルイジェルド", u"ギレーヌ", u"ナナホシ", u"ザノバ", u"クリフ",
    u"エリナリーゼ", u"ヒトガミ", u"オルステッド", u"アリエル", u"ルーク",
    u"キシリカ", u"ドワーフ", u"老デウス", u"ジュリ",   # ゼニスは上の行にある
]
# 「老デウス」は台本の中の呼び名であって、絵に写る人物ではない。
# 「デウス」を入れると全段落に当たってしまうので、入れない。


SEASON_WORDS = [
    ([u"3期", u"三期", u"\u2162", u"第3期", u"第三期"], u"\u2162"),
    ([u"2期", u"二期", u"\u2161", u"第2期", u"第二期"], u"\u2161"),
    ([u"1期", u"一期", u"\u2160", u"第1期", u"第一期"], u""),
]


def episode_folder(season, num, docs):
    """「\u2161」と 20 から、実際のフォルダ名を探す。無ければ None。"""
    want = u"無職転生%s 第%d話" % (season, num)
    if want in docs:
        return want
    for f in docs:
        if f.replace(u" ", u"") == want.replace(u" ", u""):
            return f
    return None


def explicit_episodes(paras, docs):
    """台本に「3期 第11話」と書いてあれば、それをそのまま使う。

    推測より、書いてあることの方が確かなので最優先する。
    期が書いていない段落は、直前に出てきた期を引き継ぐ。
    """
    out, cur = [], None
    for para in paras:
        for keys, mark in SEASON_WORDS:
            if any(k in para for k in keys):
                cur = mark
                break
        got = []
        for m in re.finditer(u"第\\s*([0-9０-９]{1,2})\\s*話", para):
            d = m.group(1)
            for a, b in zip(u"０１２３４５６７８９", u"0123456789"):
                d = d.replace(a, b)
            n = int(d)
            if cur is None:
                # 何期か書かれていない。決めつけずに候補を全部出す。
                # 台本に「3期の第11話」と書いておけば、ここで確定する。
                for mark in (u"\u2162", u"\u2161", u""):
                    f = episode_folder(mark, n, docs)
                    if f and f not in got:
                        got.append(f)
                continue
            f = episode_folder(cur, n, docs)
            if f and f not in got:
                got.append(f)
        out.append(got)
    return out


def uniq(xs):
    """順番を変えずに重複を取る。"""
    out, seen = [], set()
    for x in xs:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


def scout_episodes(script, emap, top=3, counts=None, have=None):
    """台本の段落ごとに、どの話数の内容にあたるかを当てにいく。

    考え方は「その話数が、その人物でどれだけ占められているか」。
      ・ロキシーが半分の絵に写っている話数 → ロキシーの話
      ・1枚だけ写っている話数             → ほぼ手がかりにならない
    枚数がないと、どの話数も同点になって順番だけで決まってしまう。

    台本が原作オリジナルなら対応する話数は本当に無いので、
    そこで「分かりません」と出るのが正しい動き。
    """
    paras = [l.strip() for l in script.replace("\r\n", "\n").split("\n")
             if l.strip() and not l.strip().startswith(u"#")
             and not l.strip().startswith(u"\u3010") and not l.strip().startswith(u"\u25a0")]
    if not emap:
        say(u"話数マップ.txt がありません。これが無いと話数は調べられません。")
        return

    import math
    cnt = counts or {}
    N = float(len(emap))
    docs = {f: set(w for w in d.split() if not w.startswith(u"_"))
            for f, d in emap.items()}
    df = {}
    for ws in docs.values():
        for w in ws:
            df[w] = df.get(w, 0) + 1

    def rare(w):
        """その語が、何話に出てくるか。珍しいほど大きい。"""
        n = df.get(w, 0)
        if not n or n >= N * 0.6:
            return 0.0
        return math.log(N / n)

    # 話数ごとの総枚数（濃さを割合で見るため）
    # _枚数 があればそれが本当の総枚数。無い古い形式では、
    # 一番多い語の枚数で代用する（その語が必ず100%になってしまう）。
    tot = {}
    for f, d in cnt.items():
        tot[f] = max(1, d.get(u"_枚数") or (max(d.values()) if d else 1))

    def share(f, w):
        """その話数で、その語がどれくらい濃いか(0〜1)。"""
        d = cnt.get(f)
        if not d or w not in d:
            return 0.0
        return d[w] / float(tot.get(f, 1))

    # ここで止める判断をする。中身の薄いカタログで出した順位は、
    # それらしく見えるぶん、外れたときに気づけない。
    # 40枚も見ていれば、割合はじゅうぶん当てになる。全部見る必要はない。
    NEED = 40
    thin = []
    if have:
        for f, n in sorted(have.items(), key=lambda x: natkey(x[0])):
            seen = cnt.get(f, {}).get(u"_枚数", 0)
            if n and seen < min(NEED, n):
                thin.append((f, seen, n))
    if thin:
        say(u"")
        say(u"══════════════════════════════════════")
        say(u"⚠ まだ見ていない画像が多いので、下の順位はあてになりません。")
        say(u"══════════════════════════════════════")
        say(u"  %d話ぶんが、まだ %d枚に足りていません。" % (len(thin), NEED))
        for f, seen, n in thin[:6]:
            say(u"    %-20s %d枚中 %d枚しか見ていません" % (f, n, seen))
        if len(thin) > 6:
            say(u"    …ほか %d話" % (len(thin) - 6))
        say(u"")
        say(u"  先にメニューの 8 →「全部見る」を実行してください。")
        say(u"  話数をまたいで順ぐりに見ていくので、途中まででも")
        say(u"  どの話数も同じくらい埋まります。各話40枚を越えたところで")
        say(u"  この注意は出なくなり、順位が使えるようになります。")
        say(u"")

    say(u"")
    say(u"台本の段落ごとに、近い話数を出します。")
    say(u"「その人物がどれだけ多く写っている話数か」で選んでいます。")
    say(u"台本に話数そのものが書いてあれば、そちらを優先します。")
    say(u"")
    said = explicit_episodes(paras, docs)
    lines_out = []
    weak = 0
    for i, para in enumerate(paras):
        名 = [c for c in CHARACTERS if c in para]
        ws = set(key_words(para))
        sc = []
        for fol in docs:
            pt = 0.0
            for w in ws:
                if w in docs[fol]:
                    pt += rare(w) * (0.4 + share(fol, w))
            当 = []
            for c in 名:
                if c in docs[fol]:
                    sh = share(fol, c)
                    add = 6.0 * rare(c) * sh      # 濃さがすべて
                    pt += add
                    # 点にならなかった人（どの話数にも出る人）は出さない。
                    # 出すと、決め手になったように見えて紛らわしい。
                    if add >= 0.5:
                        当.append(u"%s%.0f%%(%d/%d)"
                                  % (c, sh * 100,
                                     cnt.get(fol, {}).get(c, 0), tot.get(fol, 0)))
            if pt > 0:
                sc.append((pt, fol, 当))
        sc.sort(key=lambda x: (-x[0], natkey(x[1])))
        head = para[:34] + (u"…" if len(para) > 34 else u"")
        say(u"  段落%-2d  %s" % (i + 1, head))
        if 名:
            say(u"          人物: " + u" ".join(名))
        if said[i]:
            if len(said[i]) > 2:
                say(u"          ※ 台本に話数はありますが、何期かが書かれていません。")
                say(u"            台本に「3期の第11話」のように書けば1つに決まります。")
            for f in said[i]:
                say(u"          → %-20s 台本に書いてあります" % f)
            rest = [f for _, f, _ in sc[:top] if f not in said[i]][:1]
            for f in rest:
                say(u"          → %-20s (念のため)" % f)
            lines_out.append(said[i] + rest)
            continue
        best = [x for x in sc[:top] if x[0] >= 1.0]
        if not best:
            weak += 1
            say(u"          → 分かりません")
            lines_out.append(None)
            continue
        for pt, f, 当 in best:
            say(u"          → %-20s %.1f%s"
                % (f, pt, (u"   " + u" ".join(当)) if 当 else u""))
        lines_out.append([f for _, f, _ in best])

    say(u"")
    say(u"─────────────────────────────────────")
    say(u"画像プラン.txt に、段落の頭ごとにこの行を入れてください。")
    say(u"書いたところから下の行に効きます。")
    say(u"─────────────────────────────────────")
    for i, fs in enumerate(lines_out):
        if fs:
            say(u"# 段落%d" % (i + 1))
            say(u"@@話数\t" + u", ".join(fs))
    say(u"")
    say(u"─────────────────────────────────────")
    say(u"話数マップの中身（枚数がおかしいときは、ここを見てください）")
    say(u"─────────────────────────────────────")
    for f in sorted(docs, key=natkey):
        d = cnt.get(f, {})
        ch = [u"%s:%d" % (c, d[c]) for c in uniq(CHARACTERS) if d.get(c)]
        n = (have or {}).get(f, 0)
        say(u"  %-20s 見た%d枚/全%d枚  %s"
            % (f, cnt.get(f, {}).get(u"_枚数", 0), n,
               u" ".join(ch[:8]) or u"(人物なし)"))
    say(u"")
    if weak:
        say(u"%d段落は判定できませんでした。" % weak)
        say(u"アニメに無い場面（原作だけの内容）なら、それが正しい答えです。")
        say(u"その段落は @@話数 を書かず、人物のタグ（#ロキシー など）で選んでください。")


def rebuild_epmap_from_catalog(cat_path, epmap_path):
    """画像カタログから、話数マップを「語:枚数」つきで作り直す。

    話数調べは「その話数がその人物でどれだけ占められているか」で決めるので、
    枚数が無いと全部100%になって、どの話数も同じに見えてしまう。
    古い形式のマップしか無いときは、ここで作り直す。
    """
    if not os.path.exists(cat_path):
        return False
    rules = load_person_rules(u"人物ルール.txt")
    per, tot = {}, {}
    hitori = {}
    for line in io.open(cat_path, encoding="utf-8-sig", errors="replace"):
        line = line.rstrip(u"\r\n")
        if not line.strip() or line.lstrip().startswith(u"#") or u"\t" not in line:
            continue
        k, d = line.split(u"\t", 1)
        if u"/" not in k:
            continue
        fol = k.split(u"/")[0]
        per.setdefault(fol, {})
        tot[fol] = tot.get(fol, 0) + 1
        if rules:
            # 人物ルールを通してから数える。そうしないと、話数調べだけが
            # 古い判定のままになって、絵えらびと食い違う。
            hitori[k] = d
        for w in d.split():
            if w in (u"使用不可", u"文字あり", u"きわどい", u"実写"):
                continue
            per[fol][w] = per[fol].get(w, 0) + 1
    if not per:
        return False
    if rules:
        # ルールを当てた結果で数え直す。そうしないと話数調べだけが
        # 古い判定のままになって、絵えらびと食い違う。
        hitori = apply_person_rules(hitori, rules)
        per, tot = {}, {}
        for k, d in hitori.items():
            fol = k.split(u"/")[0]
            per.setdefault(fol, {})
            tot[fol] = tot.get(fol, 0) + 1
            for w in d.split():
                if w in (u"使用不可", u"文字あり", u"きわどい", u"実写"):
                    continue
                per[fol][w] = per[fol].get(w, 0) + 1
    head = (u"# 話数マップ ─ どの話数に何があるか（自動で作られます）\r\n"
            u"#\r\n"
            u"# 「語:枚数」の形で、その話数の何枚に出たかを書いてあります。\r\n"
            u"# 枚数があると、話数調べ(メニュー7)が人物の濃さで判断できます。\r\n"
            u"#\r\n"
            u"# フォルダ名\t説明\r\n")
    with io.open(epmap_path, "w", encoding="utf-8-sig", newline="") as f:
        f.write(head)
        for fol in sorted(per, key=natkey):
            ws = sorted(per[fol].items(), key=lambda x: (-x[1], x[0]))
            # _枚数 はその話数の総枚数。濃さ(何%に写っているか)を出すのに要る
            cells = [u"_枚数:%d" % tot.get(fol, 0)]
            cells += [u"%s:%d" % (w, c) for w, c in ws[:40]]
            f.write(fol + u"\t" + u" ".join(cells) + u"\r\n")
    say(u"話数マップ.txt を、枚数つきで作り直しました (%d話)" % len(per))
    return True


def epmap_has_counts(path):
    """話数マップが、濃さを出せる形（_枚数つき）になっているか。

    語ごとの枚数だけでは足りない。その話数が何枚あるかを知らないと
    「何%の絵に写っているか」が出せず、一番多い語が必ず100%になる。
    """
    try:
        for line in io.open(path, encoding="utf-8-sig", errors="replace"):
            if line.strip() and not line.lstrip().startswith(u"#") and u"\t" in line:
                return u"_枚数:" in line.split(u"\t", 1)[1]
    except Exception:
        pass
    return False


def load_epmap_counts(path):
    """話数マップを「語 → 何枚に出たか」の形で読む。

    話数調べで使う。1枚だけ写っている人と、たくさん写っている人を
    同じに扱うと、どの話数の場面かが当てられない。
    """
    out = {}
    if not os.path.exists(path):
        return out
    for line in io.open(path, encoding="utf-8-sig", errors="replace").read().replace("\r\n", "\n").split("\n"):
        if not line.strip() or line.lstrip().startswith(u"#") or u"\t" not in line:
            continue
        name, desc = line.split(u"\t", 1)
        d = {}
        for w in desc.split():
            if u":" in w:
                a, b = w.rsplit(u":", 1)
                try:
                    d[a] = int(b)
                    continue
                except ValueError:
                    pass
            d[w] = 1
        if d:
            out[name.strip()] = d
    return out


def load_epmap(path, images):
    """話数マップ(どの話数に何があるか)を読む。

    書式:  フォルダ名 <タブ> 説明（空白区切りで何個でも）
      無職転生Ⅱ 第20話	2期 転移迷宮編 ロキシー 迷宮 ゼニス パウロ

    画像カタログ.txt が 1枚ごとの説明なのに対して、こちらは話数まるごと。
    #ロキシー 迷宮 のような指定でカタログに当たりが無かったとき、
    その言葉を含む話数フォルダの画像から選べるようにする。
    """
    out = {}
    if not os.path.exists(path):
        return out
    fols = set()
    for k in images:
        if u"/" in k:
            fols.add(k.split(u"/")[0])
    n, miss = 0, []
    for line in io.open(path, encoding="utf-8-sig", errors="replace").read().replace("\r\n", "\n").split("\n"):
        if not line.strip() or line.lstrip().startswith(u"#") or u"\t" not in line:
            continue
        name, desc = line.split(u"\t", 1)
        name, desc = name.strip(), desc.strip()
        if not name or not desc:
            continue
        hit = [f for f in fols if name == f] or [f for f in fols if name in f]
        if not hit:
            miss.append(name)
            continue
        # 「語:枚数」で書かれていたら、枚数は外して語だけにする
        plain = u" ".join(w.rsplit(u":", 1)[0] if u":" in w else w
                          for w in desc.split()
                          if not w.startswith(u"_"))
        for f in hit:
            out[f] = (out[f] + u" " + plain) if f in out else plain
        n += 1
    if n:
        say(u"話数マップを読みました: %d行 → %d話に説明がつきました" % (n, len(out)))
    if miss:
        say(u"話数マップのこのフォルダ名は見つかりませんでした(%d件): %s"
            % (len(miss), u" / ".join(miss[:8])))
    return out


def check_plan_words(rules, default, catalog):
    """画像プランで使っている言葉が、カタログに本当にあるか確かめる。

    無い言葉を書いても、黙って次の候補に流れるだけなので気づけない。
    ここで名指しすれば直せる。
    """
    if not catalog:
        return
    goi = set()
    for d in catalog.values():
        goi.update(d.split())
    nai = {}
    for r in list(rules) + [[u"*", default, 0, []]]:
        key, files = r[0], r[1]
        if isinstance(key, list):
            key = u"|".join(key)
        for f in files:
            # #公式 はタグではなく「作品フォルダの1」を指す書き方。
            # ここに来るのは引けなかったときだけなので、黙って通す
            # （名指しは plan_code_naosu が済ませている）。
            if not f.startswith(u"#") or f == KOUSHIKI:
                continue
            for w in f.lstrip(u"#").split():
                if w and w not in goi:
                    nai.setdefault(w, []).append(key)
    if nai:
        # ■ **近い言葉まで出す**（2026-10-21・本人「画像の割り当て駄目」）
        #
        # 名前と回数だけでは直せない。本人は「エルフ耳」と書いたのに
        # カタログにその言葉が無く、6か所の指定が黙って空振りしていた。
        # 本人から見れば「指定したのに効いていない」＝割り当てが悪い。
        #
        # カタログの語彙から近いものを出せば、その場で直せる。
        # 当てずっぽうにしないため、① その言葉を含む/含まれる語
        # ② 文字の重なりが半分以上の語 の順で出す。
        def chikai(w):
            fukumu = sorted([g for g in goi if (w in g or g in w) and g != w],
                            key=len)[:3]
            if fukumu:
                return fukumu
            mw = set(w)
            nite = []
            for g in goi:
                kasa = len(mw & set(g))
                if kasa and kasa * 2 >= min(len(mw), len(set(g))):
                    nite.append((-kasa, len(g), g))
            return [g for (_k, _l, g) in sorted(nite)[:3]]

        say(u"")
        say(u"⚠ 画像プランのこの言葉は、カタログに一度も出てきません"
            u"（＝その指定は必ず空振りします）:")
        for w in sorted(nai, key=lambda x: -len(nai[x])):
            ch = chikai(w)
            say(u"    %-10s (%d か所)  例: %s%s"
                % (w, len(nai[w]), nai[w][0][:24],
                   u"   → 近い言葉: " + u" ".join(ch) if ch else u""))
        say(u"  使える言葉は タグ一覧.txt にあります。")
        say(u"  **「近い言葉」に書きかえると、その指定が効くようになります。**")
        say(u"")


def plan_code_naosu(rules, default, images):
    u"""画像プランに書かれた絵の番号(3-14-095)を、絵の名前に読みかえる。

    本人の27件の直しから分かったこと：
    **「どうもこんにちは」「かさです」のような決まり文句は、
    中身で選ぶものではなく、毎回この絵と決まっている。**
    タグで近いものを探させるのではなく、絵そのものを指せるようにする。

    番号で書いた絵は「人が見て選んだ絵」として扱われるので、
    使用不可の判定も、使いすぎの上限も越えて、そのまま使われる。

    あわせて `#公式` も読みかえる（本人の指定・2026-11-10）。
    その行の `@@話数`（20選では作品フォルダ）の中から
    **ファイル名が「1」の絵**を引く。番号では指せない ──
    `code_norm` は「期-話-通し番号」で、第N話の形の話数フォルダ専用。
    引けなかったら落として、次の候補（タグ）に任せ、**名前で言う。**
    """
    naoshita, fumei = 0, []
    kou, kou_nai = 0, []

    def hitotsu(f, fols):
        # #公式 … その作品フォルダの「1」。@@話数 の中だけで探す。
        if f == KOUSHIKI:
            atta = koushiki_e(fols, images)
            if atta:
                return atta
            kou_nai.append(fols[0] if fols else u"(@@話数なし)")
            return None          # 落として、次の候補（タグ）に任せる
        if f.startswith(u"#") or f.startswith(u"@") or not code_norm(f):
            return f
        atta = code_to_img(f, images)
        if atta:
            return atta
        fumei.append(f)
        return f

    def hitokumi(moto, fols):
        u"""候補の並びを読みかえる。#公式 が引けなかったものは落とす。

        返すのは (読みかえた並び, 読みかえた数, 公式画像を当てた数)。
        全部落ちてしまうときは、元のまま返します
        （候補が空の規則を作ると、その行の指定がまるごと消えるので）。
        """
        ato = [hitotsu(f, fols) for f in moto]
        nokori = [f for f in ato if f is not None]
        if not nokori:
            return list(moto), 0, 0
        kazu = sum(1 for a, b in zip(moto, ato) if b is not None and a != b)
        # 引けた #公式 だけを数える（引けなかったものは落ちているので数えない）
        k = sum(1 for a, b in zip(moto, ato)
                if a == KOUSHIKI and b is not None)
        # 番号の読みかえと公式画像は別の行で出すので、数も分ける
        return nokori, kazu - k, k

    for r in rules:
        mae = list(r[1])
        r[1], kazu, k = hitokumi(mae, r[3] if len(r) > 3 else [])
        naoshita += kazu
        kou += k
    mae = list(default)
    default, kazu, k = hitokumi(mae, [])
    naoshita += kazu
    kou += k
    if naoshita:
        say(u"画像プランの絵の番号 %d個を、絵の名前に読みかえました" % naoshita)
    if kou:
        say(u"公式画像（作品フォルダの「1」）を %d か所に当てました" % kou)
    for f in sorted(set(fumei)):
        say(u"  × 画像プランの %s に当たる絵が画像フォルダにありません" % f)
    # ■ 公式画像が無いときは**黙って別の絵にしない**
    #   作品の頭の1文は本人の指定で公式画像なので、無いなら名前で言う。
    for fol in sorted(set(kou_nai)):
        say(u"  × %s に公式画像（1.jpg など）がありません"
            u"（%s）" % (fol, u"作品の頭はその作品の別の絵になります。公式画像は「1」という名前で"
                           u"フォルダに入れてください" if OSUSUME[0] else u"作品の頭はタグの絵になります"))
    return rules, default


_KEKKA = [u"まだ"]


def kekka_karu():
    u"""前後の文を読む道具（miru_kekka）を借りる。無ければ None。

    ■ なぜ借りるのか ─ 置き場所を2か所にしない（2026-10-10）

    「前後の文から誰の話か読む」は `miru_kekka.bunmyaku` にあり、
    **本人が理由を書いてくれた9件（29〜37番）で 9/9 通っている。**
    同じものを make_slideshow にも書くと、片方を必ず直し忘れる
    （メモリ「同じ名前を2か所に書くと片方を必ず忘れる」）。
    だから**借りる。** 置き場所は miru_kekka のまま1か所。

    検査の作業場所には miru_kekka を持ち込まないことがあるので、
    無ければ今までどおり「その行の本文だけ」で動く（止めない）。
    """
    if _KEKKA[0] == u"まだ":
        _KEKKA[0] = None
        try:
            import miru_kekka as _mk
            try:
                _mk.KAWARI.update(_mk.load_kawari(u"人物ルール.txt"))
            except Exception:
                pass
            _KEKKA[0] = _mk
        except Exception:
            _KEKKA[0] = None
    return _KEKKA[0]


def bunmyaku_hito(slots, idx, oboe=None, omomi_mo=False):
    u"""その区切りが「誰の話か」を、**前後の文から**読んで重い順に返す。

    ■ ここが本人の直しの正体だった（2026-10-10）

    本人の第6回のログ:

        画像プランを使いました: 225枚が直接一致 / **0枚がセリフの人名から**

    本番の割り当ては、字幕1枚の本文しか見ていなかった。
    だから人の名前が入っていない字幕 ──

        「この子供には名前があって、」  「ララといいます。」  「それが、」

    では誰の話か分からず、前の行の絵を引き継ぐか既定の絵になっていた。
    本人はこの3枚とも手で直している（22・23・26番）。

    前後を読む道具は既にあって 9/9 通っていたのに、
    **本番では呼んでいなかった。** ここで呼ぶ。
    """
    mk = kekka_karu()
    tx = slots[idx][2] if idx < len(slots) else u""

    def dame():
        j = [c for c in uniq(CHARACTERS) if c in (tx or u"")]
        return (j, dict((c, 1.0) for c in j)) if omomi_mo else j

    if mk is None:
        return dame()
    if oboe is not None and u"rows" in oboe:
        rows, han = oboe[u"rows"], oboe[u"han"]
    else:
        rows = [{u"text": (x[2] or u""), u"no": i + 1}
                for i, x in enumerate(slots)]
        try:
            han = mk.bun_han(rows)
        except Exception:
            han = None
        if oboe is not None:
            oboe[u"rows"], oboe[u"han"] = rows, han
    try:
        omomi = mk.bunmyaku(rows, idx, han=han)
    except Exception:
        return dame()
    # その行に名前が出ている人は、重みが同じなら先にする
    jibun = set(c for c in uniq(CHARACTERS) if c in (tx or u""))
    jun = [c for c in sorted(omomi, key=lambda c: (-omomi[c], c not in jibun, c))
           if c in uniq(CHARACTERS)]
    return (jun, omomi) if omomi_mo else jun


# 「同点」とみなす重みの差。これ以内で並んでいる人は、同じくらい主役。
DOUTEN = [0.06]


def hito_fuda(slots, idx, oboe=None):
    u"""試す #指定 を、良い順に返す。**同点なら「二人そろった絵」を先に。**

    ■ 本人の書いた理由がそのまま条件になっている（2026-10-10）

      29「この子供という言葉から、前後の文章からルーデウスとロキシーの
          子供であるとわかるため、**二人が写った画像が望ましい**」
      30「ララはまだアニメで生まれていないので、
          ルーデウスとロキシーの**二人が写った画像が望ましい**」

    前後を読んだ重みを見ると、そこがちゃんと同点になっていた。

        29番  ルーデウス 0.95 / ロキシー 0.95 / ヒトガミ 0.50
        30番  ルーデウス 0.80 / ロキシー 0.80 / ヒトガミ 0.70
        34番  オルステッド 0.90 / ヒトガミ 0.70     ← ここは単独

    **同点は「どちらか」ではなく「二人」の合図。**
    だから先に「#ルーデウス ロキシー」を試す。
    カタログの説明は空白区切りで、#指定 は全部そろって初めて当たるので、
    二人写っている絵だけに当たる。無ければ1人ずつに落ちる。
    """
    r = bunmyaku_hito(slots, idx, oboe, omomi_mo=True)
    jun, omomi = r if isinstance(r, tuple) else (r, {})
    if not jun:
        return []
    ue = omomi.get(jun[0], 1.0)
    douten = [c for c in jun if omomi.get(c, 0.0) >= ue - DOUTEN[0]]
    fuda = []
    if len(douten) >= 2:
        fuda.append(u" ".join(douten[:2]))
    fuda.extend(jun)
    return fuda


BAMEN = u"章の場面.txt"


def shou_namae(t):
    u"""章の名前をくらべる形にそろえる（\\N は空白にする）。"""
    return u" ".join((t or u"").replace(u"\\N", u" ").split())


def load_bamen(path=BAMEN):
    u"""章の場面.txt を読む → {章名: [(話数フォルダ, 下限, 上限)]}

    ■ なぜコマ番号なのか（2026-10-11・本人の26件から）

    カタログの説明は当てにならない。本人が選んだ絵を引いてみると

        3-14-152 →「エリス 赤髪 鎧 剣」  （セリフはルーデウスとロキシーの子供）
        3-14-080 →「ロキシー 紫髪」      （ロキシーは青髪）
        3-14-157 →「文字あり 使用不可」  （本人がそれを選んでいる）

    **「選んだ絵のタグを学ぶ」は天井が低い。**

    いっぽうコマ番号は切り出した順の番号なので、
    話数の中の「時間の位置」＝**どの場面か**をそのまま表す。
    本人の26件を章ごとに並べると、きれいに固まっていた。

        はじめに        Ⅲ11 コマ105〜142 / Ⅲ12 コマ44〜70
        ヒトガミの目的  Ⅲ14 コマ78〜157

    Ⅲ第11話は166枚あるのに、選ばれたのは 105〜142 だけ。
    ここを使えば、**カタログが間違っていても場面は合う。**

    範囲は「先に使う」だけで、しばりではない。
    手本が少ないうちは範囲が狭いので、外も使えるようにしておく。
    """
    out = {u"章": {}, u"言葉": []}
    if not os.path.exists(path):
        return out
    nama = io.open(path, encoding="utf-8-sig", errors="replace").read() \
        .replace(u"\r\n", u"\n")
    for line in nama.split(u"\n"):
        t = line.strip()
        if not t or t.startswith(u"#"):
            continue
        c = t.split(u"\t")
        if len(c) < 3:
            continue
        m = re.match(r"\s*(\d+)\s*-\s*(\d+)\s*$", c[2])
        if not m:
            continue
        han = (c[1].strip(), int(m.group(1)), int(m.group(2)))
        na = c[0].strip()
        # ■ 「＊言葉」で書くと、章より強い（2026-10-11・本人の指定）
        #
        # 本人の言葉:
        #   「『ロキシーを殺す』などの字幕の場合は、
        #     ロキシーが実際に死んだ時の画像などが適していると考えます」
        #
        # つまり欲しいのは「誰が写っているか」ではなく
        # **その字幕が指している出来事の場面**。
        # 章ぜんぶではなく、その言葉が出てくる字幕だけに効かせたいので、
        # 言葉で書ける行を別に持つ。章の行より先に見る。
        if na.startswith(u"＊") or na.startswith(u"*"):
            kotoba = na[1:].strip()
            if kotoba:
                out[u"言葉"].append((kotoba, han))
        else:
            out[u"章"].setdefault(shou_namae(na), []).append(han)
    return out


def koma_bangou(k):
    u"""絵の名前から、話数の中のコマ番号を取る。無ければ None。"""
    if not k or u"/" not in k:
        return None
    m = re.match(r"(\d+)", os.path.basename(k.split(u"/", 1)[1]))
    return int(m.group(1)) if m else None


def assign_images(slots, images, rules, default, catalog=None, epmap=None,
                  focus=None, mitame=None, chaps=None):
    """画像プランに従って、スロットごとに絵を決める。

    「@第11話」のように書くと、そのフォルダの画像を順に使う。
    同じ @ を何度書いても、使うたびに次の絵へ進むので、
    同じ話数を指定しても同じ絵が続かない。
    """
    check_plan_words(rules, default, catalog)
    # クレジット・実写・きわどい画面は、動画に出してはいけない。
    # カタログで「使用不可」と印のついた絵は、はじめから候補から外す。
    #
    # ただし、画像プランにファイル名を直接書いたものは外さない。
    # それは自動で選んだ絵ではなく、人が見て選んだ絵なので、
    # こちらの判定より本人の指定を優先する。
    tebiki = set()
    for items in [r[1] for r in rules] + [default]:
        for f in items:
            if not (f.startswith(u"#") or f.startswith(u"@")):
                tebiki.add(f)
    dame = set()
    if catalog:
        for k, d in catalog.items():
            if u"使用不可" in d.split() and k not in tebiki:
                dame.add(k)
    # ■ 話数まるごと使えないものは、話数マップで外す（2026-10-15・本人の採点）
    #
    # 本人の採点で「ひどい」20件のうち7件が、**同じ1枚**だった。
    #
    #   無職転生Ⅱ 特番/001  … 7回
    #
    # 「特番」は実写の声優インタビューで、**1枚も動画に出せない。**
    # 話数マップにもそう書いてある。
    #
    #   無職転生Ⅱ 特番	2期 特番 実写 インタビュー / 実写 声優 インタビュー 特番
    #
    # それでも出ていた理由は、1枚ごとの「使用不可」が
    # **カタログに載っている絵にしか付いていない**から。
    # 039 には付いていたが、001 には付いていなかった。
    # 1枚ずつ印を付けていくやり方では、カタログに無い絵は必ず漏れる。
    #
    # **話数まるごとで外せるようにする。** 話数マップの説明に
    # 「実写」か「使用不可」があれば、その話数の絵は候補に入れない。
    # （画像プランに名前で直接書いたものは、本人の指定なので残す）
    fol_dame = set(f for f, d in (epmap or {}).items()
                   if any(w in (d or u"").split()
                          for w in (u"使用不可", u"実写")))
    if fol_dame:
        for k in images:
            if u"/" in k and k.split(u"/")[0] in fol_dame and k not in tebiki:
                dame.add(k)
        say(u"話数まるごと使えないフォルダを %d 外しました: %s"
            % (len(fol_dame), u" / ".join(sorted(fol_dame))))
    nokoshita = sorted(k for k in tebiki
                       if catalog and u"使用不可" in (catalog.get(k) or u"").split())
    if dame:
        mae = len(images)
        images = [k for k in images if k not in dame]
        say(u"使用不可の絵を %d枚 外しました (残り %d枚)" % (mae - len(images), len(images)))
    if nokoshita:
        say(u"次の絵は「使用不可」ですが、画像プランに直接書かれているので残します:")
        for k in nokoshita:
            say(u"    " + k)
    known = set(images)
    pools = {}
    bun_oboe = {}        # 前後を読むための覚え書き（毎回作り直さない）

    def hito_jun(idx, tx):
        u"""この区切りが誰の話か。前後の文を読んで重い順に。"""
        if idx is None:
            return [c for c in uniq(CHARACTERS) if c in (tx or u"")]
        return bunmyaku_hito(slots, idx, bun_oboe)

    cat = catalog or {}
    emap = epmap or {}
    via_ep, via_wide = set(), set()

    # 対象話数(@@話数)。左に書いたものほど先に探す。
    folders = []
    for k in images:
        f = k.split(u"/")[0] if u"/" in k else u""
        if f and f not in folders:
            folders.append(f)
    def resolve_focus(want):
        """書かれた話数名を、実際のフォルダ名の並びに直す。

        ■ ぴったり同じ名前があれば、**それだけ**を使う（2026-11-11）

        前は `w == f or w in f` で、部分一致したものを全部入れていた。
        本人のフォルダには「七つの大罪」と「sin 七つの大罪」が両方あり、
        「七つの大罪」と書くと**別の作品の絵まで対象に入る。**
        （「マギ」は「魔法少女まどか☆マギカ」にも当たる）
        ぴったりが無いときだけ、今までどおり部分一致で探す。
        """
        return fol_ate(want, folders)

    missing_focus = set()
    for want in [focus] + [r[3] for r in rules if len(r) > 3]:
        if want and not resolve_focus(want):
            missing_focus.add(u", ".join(want))
    for w in sorted(missing_focus):
        if not OSUSUME[0]:        # おすすめ紹介の回は、あとの「フォルダが無い章」で名前を出す
            say(u"対象話数に書かれた話数が見つかりません: " + w)

    base_fols = resolve_focus(focus)
    # base_fols は章ごとに差し替わるので、「もともとの既定」を別に取っておく。
    # 偏りの警告は、こちらと比べないと意味が変わってしまう。
    moto_base = list(base_fols)
    if base_fols and not OSUSUME[0]:
        say(u"対象話数(既定): " + u" / ".join(base_fols))
    used_focus = set()

    # いま効いている話数。規則ごとに differ するので、その都度入れ替える。
    cur = {"fols": base_fols, "rank": dict((f, i) for i, f in enumerate(base_fols)),
           "shou": u""}
    bamen = load_bamen()
    if bamen[u"章"] or bamen[u"言葉"]:
        say(u"章の場面を読みました: 章 %d件 / 言葉 %d件"
            u"（本人が選んだコマ番号の範囲）"
            % (len(bamen[u"章"]), len(bamen[u"言葉"])))

    def bamen_han():
        u"""いまの字幕に効く範囲。**言葉の指定が章より強い。**"""
        tx = cur.get("tx") or u""
        kotoba = [h for (k2, h) in bamen[u"言葉"] if k2 and k2 in tx]
        if kotoba:
            return kotoba
        return bamen[u"章"].get(cur.get("shou") or u"") or []

    def bamen_naka(k):
        u"""その絵が、本人が選んだコマ番号の範囲に入っているか。"""
        if not (bamen[u"章"] or bamen[u"言葉"]):
            return False
        han = bamen_han()
        if not han:
            return False
        fol = k.split(u"/")[0] if u"/" in k else u""
        n = koma_bangou(k)
        if n is None:
            return False
        return any(f == fol and lo <= n <= hi for (f, lo, hi) in han)

    def _in_focus(k):
        return k.split(u"/")[0] in cur["rank"] if u"/" in k else False

    def tooi(fol):
        u"""対象話数から、その話数までの**遠さ**。

        ■ 外に出るのが悪いのではなく、**一期まで飛ぶのが悪い**
          （2026-10-10・本人の26件から）

        本人も 22番「この子供には名前があって、」で Ⅲ第8話を選んでいる。
        対象話数(Ⅲ11/Ⅲ12/Ⅲ14)の外だが、**同じ三期の近い話数**だった。
        いっぽう機械は 無職転生 第9話を 34枚・第12話を 29枚 使っていた。
        三期の話をしている所に**一期の絵**が出ていたということ。

        だから「外に出さない」ではなく「近い所から順に」にする。
        期がちがうのは重く、同じ期の中の話数のちがいは軽く見る。
        """
        ke = fol_code(fol)
        if not ke:
            return 10 ** 5
        chikai = 10 ** 5
        for f2 in cur["fols"]:
            k2 = fol_code(f2)
            if not k2:
                continue
            # 期が1つちがうと 100話ぶん遠い、くらいに重く見る
            d = abs(ke[0] - k2[0]) * 100 + abs(ke[1] - k2[1])
            chikai = min(chikai, d)
        return chikai

    def hito_awase(k):
        u"""その絵に写っている人が、この字幕の人と合っているか。

        ■ 本人の指摘（2026-10-12）

        > やはりさすがに字幕の登場人物と画像の登場人物ぐらいは
        > 合わせられるようにしてください。こんなとこまで私で指定するのは
        > 時間の無駄です。

        もっともで、ここが抜けていた。前は「誰の話か」を読む仕組み
        （bunmyaku_hito）を**絵が1枚も見つからなかったときの逃げ道**
        にしか置いていなかった。本人のログは `0枚がセリフの人名から`
        ＝ **その道は一度も通っていない。** だから
        「ヒトガミの話なのにロキシーの絵」が普通に出ていた。

        いまは並び順の中に入れる。`#アップ` や `#少年少女` のように
        人を指定していない札でも、**別人だけが写った絵は後ろへ回る。**

        返す値（小さいほど先）
          0 … 字幕の人が写っている
          1 … 絵に人が書かれていない（カタログが空。分からないので責めない）
          2 … 別人だけが写っている

        2 を「使わない」ではなく「後ろ」にしているのは、カタログの説明が
        外れていることがあるから（3-14-152 が「エリス」など）。
        候補がそれしか無ければ、やはりそれを使う。
        """
        hoshii = cur.get("hito") or set()
        if not hoshii:
            return 1
        setsu = cat.get(k) or u""
        if not setsu:
            return 1
        utsutte = [c for c in CHARACTERS if c in setsu]
        if not utsutte:
            return 1
        return 0 if any(c in hoshii for c in utsutte) else 2

    def _order(lst):
        """対象話数に書いた順に並べる。

        書いていない話数は後ろ。**そのうしろの並びは「遠さ」順。**
        前はここが natkey（名前順）だけだったので、外へ広げたときに
        一期の絵が先に来ていた。
        """
        r = cur["rank"]

        def kagi(k):
            fol = k.split(u"/")[0] if u"/" in k else u""
            i = r.get(fol)
            # **字幕の人と絵の人が合っているか**（2026-10-12・本人の指摘）
            hi = hito_awase(k)
            # 同じ話数の中では、**本人が選んだ場面のコマを先に**
            ba = 0 if bamen_naka(k) else 1
            if i is not None:
                return (0, i, hi, ba, 0, natkey(k))
            return (1, 0, hi, ba, tooi(fol), natkey(k))
        return sorted(lst, key=kagi)

    def _match(key, hiroi=False):
        """@ はファイル名/フォルダ名で、# は説明で探す。

        # は ① 画像カタログ(1枚ごと) → ② 話数マップ(話数まるごと) の順。
        ②で拾ったものは「話数から選んだ」印をつけて、あとでまとめて知らせる。

        hiroi=False のときは、対象話数の外まで探しにいかない。
        「#ルーデウス 戦闘」が対象話数に無いなら、勝手に他の期から
        拾ってくるのではなく、カンマの次の候補「#ルーデウス」に譲る。
        全部の候補が外れたときだけ hiroi=True でもう一度探す。
        @ 指定は「この話数から」と自分で書いたものなので、この制限はかけない。
        """
        if key.startswith(u"#"):
            words = [w for w in key[1:].replace(u"　", u" ").split() if w]

            def by_cat(pool):
                return [k for k in pool if cat.get(k) and all(w in cat[k] for w in words)]

            def by_epmap(pool):
                u"""話数マップ(話数まるごと)から探す。

                ■ 「話数まるごと」でも、別の人が写っている絵は外すこと

                前はその話数の絵をぜんぶ返していた。
                Ⅱ第14話の説明には「ロキシー」と書いてあるので、
                #ロキシー がその話数の絵ぜんぶに当たり、
                シルフィエットの絵が「ここにロキシーがいました」に出た（3か所）。
                1枚ごとの説明があるなら、そこに別の人の名前しか無い絵は外す。
                説明が無い絵は、そのまま候補に残す（それがこの仕組みの役目）。
                """
                fs = set(f for f, d in emap.items() if all(w in d for w in words))
                # 誰の絵が欲しいかは、#指定 だけでなく**セリフ**からも取る。
                #
                # 「ここにロキシーがいました。」で シルフィエット の絵が出ていた。
                # 当て方は #ロキシー が外れると #青髪 帽子 に落ちるが、
                # そこには人の名前が入っていないので、せっかくの
                # 「別の人の絵は外す」が効かなかった。
                # オルステッドの2か所も同じ理由。
                hoshii = [w for w in words if w in uniq(CHARACTERS)]
                # #指定 に人が書いていなければ、**前後の文から**読む。
                # 前は cur["tx"]（その行の本文）だけを見ていたので、
                # 「それが、」のような行では誰も分からなかった。
                for c in hito_jun(cur.get("idx"), cur.get("tx")):
                    if c not in hoshii:
                        hoshii.append(c)
                betsu = [c for c in uniq(CHARACTERS) if c not in hoshii] if hoshii else []
                out2 = []
                for k in pool:
                    if (k.split(u"/")[0] if u"/" in k else u"") not in fs:
                        continue
                    if betsu:
                        w2 = cat.get(k)
                        if w2 and not any(h in w2 for h in hoshii) \
                                and any(c in w2 for c in betsu):
                            continue        # 別の人だと分かっている絵は使わない
                    out2.append(k)
                return out2

            if cur["rank"]:
                inside = [k for k in images if _in_focus(k)]
                hit = by_cat(inside)
                if hit:
                    return _order(hit)
                hit = by_epmap(inside)
                if hit:
                    via_ep.add(key)
                    return _order(hit)

            if cur["rank"] and not hiroi:
                return []
            hit = by_cat(images)
            if hit:
                if cur["rank"]:
                    via_wide.add(key)
                return _order(hit)
            hit = by_epmap(images)
            if hit:
                via_ep.add(key)
                if cur["rank"]:
                    via_wide.add(key)
                return _order(hit)
            return []
        return _order([k for k in images if key in k])

    # 直前に使った絵をおぼえておき、同じ絵が近くで何度も出ないようにする。
    # 句読点ごとに絵を変えたい、という狙いのための仕組み。
    saikin = []
    mitame = mitame or MITAME_KITEI
    jougen = max(1, int(mitame.get(u"同じ絵の上限", 3)))
    afure = [0]

    # 動画ぜんぶで、同じ絵を何回まで使ってよいか。
    # 同じ風景ばかり流れると、どこの話か分からなくなるため。
    tsukai = {}

    def oboeru(k):
        saikin.append(k)
        if len(saikin) > AVOID_WINDOW:
            del saikin[0]
        tsukai[k] = tsukai.get(k, 0) + 1

    # 章の話数の中にある絵を、まるごと並べたもの（話数の組ごとに1回だけ作る）
    hoka_pool = {}
    DAME = (u"使用不可", u"クレジット", u"実写", u"テロップ", u"提供")

    def karu(mada_dake=False):
        u"""同じ話数の中から、まだ上限に達していない絵を借りる。

        mada_dake=True のときは「**1度も使っていない絵**」だけを返す。
        交互に出るのを止めるために、繰り返す前にここを見にくる。

        ■ 借りるときも「誰が写っているか」を見ること

        はじめ、話数さえ合っていればどれでもよいことにしたら、
        「ヒトガミの目的は、」にルーデウスの絵が当たるようになった。
        同じ絵の使いすぎは直ったが、人ちがいが16件に増えた（うち10件がヒトガミ）。
        セリフに出てくる人が写っている絵を先に探し、
        いなければ、その人が写っていない絵を借りる。
        """
        # mada_dake のときは「1度も使っていない」＝ 回数 < 1
        kagiri = 1 if mada_dake else jougen
        fk = u"|".join(cur["fols"])
        if not fk:
            return None
        if fk not in hoka_pool:
            sou = []
            for k in images:
                if u"/" not in k or k.split(u"/")[0] not in cur["rank"]:
                    continue
                w = setsumei(catalog, k)
                if not w or any(x in w for x in DAME):
                    continue        # 説明の無い絵と、出してはいけない絵は借りない
                sou.append(k)
            hoka_pool[fk] = _order(sou)

        tx = cur.get("tx") or u""
        hoshii = [c for c in uniq(CHARACTERS) if c in tx]
        if hoshii:
            # セリフに人の名前が出ているときは、その人の絵しか借りない。
            #
            # 「ヒトガミの目的は、」にルーデウスの絵が当たるくらいなら、
            # ヒトガミの絵を4回目に使うほうがよい。
            # 本人がいちばん先に言ったのが「画像と字幕の内容がずれている」なので、
            # 絵の変化より、誰の話かが合っていることを上に置く。
            dewa = []
            for c in hoshii:
                dewa.extend([c] + ONAJI_HITO.get(c, []) + MITAME.get(c, []))
            for nokeru in (True, False):      # まず最近つかっていないものから
                for k in hoka_pool[fk]:
                    if tsukai.get(k, 0) >= kagiri:
                        continue
                    if nokeru and k in saikin:
                        continue
                    w = setsumei(catalog, k)
                    if any(x in w for x in dewa):
                        return k
            return None        # その人の絵が無い → 繰り返してでもその人にする

        # ■ 字幕に名前が無くても、**前後から読んだ人**で探す
        #   （2026-10-13・本人「画像と字幕での登場人物も乖離のある部分が多い」）
        #
        # 前はここで「話数さえ合っていればよい」としていたので、
        # 「その日記を読んでしまいました。」「親切に見えたあの助言が、」
        # のような名前の無い字幕に、誰の絵でも入っていた。
        # cur["hito"] は前後の文を読んだ結果なので、それを使う。
        mawari = cur.get("hito") or set()
        if mawari:
            for nokeru in (True, False):
                for k in hoka_pool[fk]:
                    if tsukai.get(k, 0) >= kagiri:
                        continue
                    if nokeru and k in saikin:
                        continue
                    w = setsumei(catalog, k)
                    if any(x in w for x in mawari):
                        return k

        # それでも見つからなければ、話数さえ合っていればよいとして借りる。
        for k in hoka_pool[fk]:
            if tsukai.get(k, 0) < kagiri and k not in saikin:
                return k
        for k in hoka_pool[fk]:
            if tsukai.get(k, 0) < kagiri:
                return k
        return None

    def resolve(f, hiroi=False):
        if not (f.startswith(u"@") or f.startswith(u"#")):
            return f
        key = f[1:].strip() if f.startswith(u"@") else f
        # 候補の並びは覚えておいて使い回すが、**誰のセリフかも鍵に入れること。**
        #
        # 入れていなかったので、「話数まるごとから選ぶときに別の人の絵を外す」が
        # 一度も効かなかった。その章で最初に #青髪 帽子 を引いたのが
        # ロキシーの出てこない行だったため、シルフィエットの絵が入った並びが
        # そのまま残り、あとのロキシーの行も全部それを使っていた。
        # （点数も中身も前の回とまったく同じになり、気づけた）
        dare = u",".join(sorted(c for c in uniq(CHARACTERS)
                                if c in (cur.get("tx") or u"")))
        pk = (u"|".join(cur["fols"]), key, hiroi, dare)
        if pk not in pools:
            pools[pk] = [_match(key, hiroi), 0]
        lst, i = pools[pk]
        if not lst:
            if not hiroi:
                return resolve(f, True)   # 話数の中に無いときだけ広げる
            return f
        n = len(lst)
        # ■ **まだ使っていない絵を先に取る**（2026-10-20・本人の指摘）
        #
        # > 絵の割り当てはひどくなりました
        #
        # 前は順送りで「上限(3回)未満なら取る」だった。
        # そこへ「最近つかった絵は避ける」が掛かるので、
        # 候補が2枚しか無い章では **2枚がピンポンする。**
        # 本人の v163 の一覧に、はっきり出ていた:
        #
        #   070→9話/026  071→9話/045  072→9話/026
        #   073→9話/045  074→9話/026  075→9話/045
        #
        # 本人の指定(手本.tsv)は 26枠に20枚で、同じ絵は多くても2回。
        # **交互は1つもない。** つまり本人は「まだ使っていない絵」を探している。
        # だから「上限未満」ではなく「**使った回数がいちばん少ない**」で選ぶ。
        mada = [k for k in lst if tsukai.get(k, 0) == 0]
        for k in mada:
            if k not in saikin:
                return k
        if mada:
            return mada[0]
        # ② 候補はぜんぶ1回以上使っている。
        #    **ここで繰り返す前に、同じ話数の未使用の絵を見にいく。**
        #    話数は合っているのだから、同じ絵を2回出すより良い。
        k = karu(mada_dake=True)
        if k:
            return k
        # ③ それでも無ければ、上限未満のうち回数のいちばん少ないもの。
        kouho = [k for k in lst if tsukai.get(k, 0) < jougen]
        if kouho:
            soto = [k for k in kouho if k not in saikin]
            return min(soto or kouho,
                       key=lambda x: (tsukai.get(x, 0), lst.index(x)))
        # ④ 候補がぜんぶ上限。章の話数の中から、まだ余裕のある絵を借りる。
        #
        #    ここが無いと、候補が1枚しかない章で同じ絵が何度も出ます。
        #    実際「助言② ウェンポートの路地裏」の章で、38行を18種でまかない、
        #    1枚が16回出ました（上限は3）。
        #    話数は合っているのだから、同じ話数の別の絵にするほうが良い。
        k = karu()
        if k:
            return k
        # ④ それでも無いときだけ、いちばん使っていないものを繰り返す。
        afure[0] += 1
        k = min(lst, key=lambda x: (tsukai.get(x, 0), lst.index(x)))
        pools[pk][1] = i + 1
        return k

    # 存在しない指定を知らせる
    missing, ambiguous = set(), set()
    base = {}
    for k in images:
        base.setdefault(k.split(u"/")[-1], []).append(k)

    # ■ **ここで _match を使ってはいけない**（2026-10-22・嘘の知らせを出した）
    #
    # _match は「いま見ている段落の対象話数の中だけ」を探す作り
    # （`cur["rank"]` があると、外まで探しに行かない）。
    # ところがここは割り当てが終わったあとなので、
    # **最後の段落の枠が残ったまま**。その枠で全部の行を調べていた。
    #
    # 本人の回のログ: 「大人 13枚 / 子供 0枚」。
    # 5827枚に説明がついているのに、この数は小さすぎる。
    # 13枚は「最後の段落の対象話数の中の 大人」だった。
    # #キシリカ も #シルフィエット も、そこに居ないだけで
    # 「どの絵にも当たりません」と出ていた。**人物ルールは正しかった。**
    #
    # ここが見たいのは「その言葉がカタログのどこかにあるか」なので、
    # 枠を外して全部から探す。
    # 言葉 → その言葉を持つ絵、の索引。670行 × 5688枚を素直に回すと
    # 十数秒かかるので、1回だけ作って使い回す。
    goi_idx = {}
    for _k in images:
        _d = cat.get(_k)
        if _d:
            for _w in set(_d.split()):
                goi_idx.setdefault(_w, set()).add(_k)

    _mochi_oboe = {}

    def _mochi(w):
        u"""その言葉を持つ絵。**元と同じく、部分一致で探す**（「髪」→「茶髪」）。"""
        if w in _mochi_oboe:
            return _mochi_oboe[w]
        out = goi_idx.get(w)
        if out is None:
            out = set()
            for g, ks in goi_idx.items():
                if w in g:
                    out |= ks
        _mochi_oboe[w] = out
        return out

    def _zenbu(f):
        if f.startswith(u"@"):
            return [k for k in images if f[1:].strip() in k]
        words = [w for w in f.lstrip(u"#").replace(u"　", u" ").split() if w]
        if not words:
            return []
        hit = None
        for w in words:
            mochi = _mochi(w)
            if not mochi:
                hit = None
                break
            hit = set(mochi) if hit is None else (hit & mochi)
            if not hit:
                break
        if hit:
            return list(hit)
        fs = set(fo for fo, d in (emap or {}).items()
                 if all(w in d for w in words))
        return [k for k in images if u"/" in k and k.split(u"/")[0] in fs]

    # カンマ区切りは「見つからなければ次」なので、
    # 1つでも当たった行は問題なし。全部外れた行だけを知らせる。
    for items in [r[1] for r in rules] + [default]:
        hit_any, bad = False, []
        for f in items:
            if f.startswith(u"@") or f.startswith(u"#"):
                if _zenbu(f):
                    hit_any = True
                else:
                    bad.append(f)
            elif f in known:
                hit_any = True
            elif len(base.get(f, [])) > 1:
                ambiguous.add(f)
            else:
                bad.append(f)
        if not hit_any:
            for f in bad:
                missing.add(f)
    if missing and not OSUSUME[0]:     # おすすめ紹介の回はタグを使っていない
        # ■ **どの言葉で落ちたのかまで出す**（2026-10-22・本人「割り当てダメ」）
        #
        # 前は行を並べるだけだった。「#白髪 エルフ耳 が当たりません」と
        # 言われても、白髪が無いのかエルフ耳が無いのかが分からない。
        # **直せない知らせは、無いのと同じ。**
        #
        # 言葉ごとに「その言葉を持つ絵が何枚あるか」を数えて並べる。
        # 0枚の言葉が犯人で、そこだけ書きかえれば行が生きる。
        # 人の名前が 0枚なら、それは 人物ルール.txt の条件に当てはまる絵が
        # 1枚も無いということなので、そちらを直す。
        def kazu(w):
            u"""その言葉を持つ絵が、**カタログ全体で**何枚あるか。"""
            try:
                return len(_mochi(w))
            except Exception:
                return -1

        say(u"この行はどの絵にも当たりませんでした"
            u"（カタログ全体で探しています。既定の絵になります）:")
        for f in sorted(missing):
            kotoba = [w for w in f.lstrip(u"#@").split() if w]
            uchiwake = []
            for w in kotoba:
                n2 = kazu(w)
                uchiwake.append(u"%s %s" % (w, u"**0枚**" if n2 == 0
                                            else (u"%d枚" % n2 if n2 > 0 else u"?")))
            say(u"    %-18s %s" % (f, u" / ".join(uchiwake)))
        say(u"  **0枚** と出た言葉が原因です。タグ一覧.txt の言葉に書きかえてください。")
        say(u"  人の名前が 0枚のときは、人物ルール.txt のその人の条件に"
            u"当てはまる絵が1枚もありません（条件のほうを直します）。")
    wide = []
    for items in [r[1] for r in rules] + [default]:
        for f in items:
            if f.startswith(u"@"):
                fols = set(k.split(u"/")[0] for k in _match(f[1:].strip()) if u"/" in k)
                if len(fols) > 1:
                    wide.append((f, sorted(fols)))
    if wide:
        seen = set()
        say(u"この @ 指定は複数の話数フォルダに当たります(狙いどおりか確認してください):")
        for f, fl in wide:
            if f in seen:
                continue
            seen.add(f)
            if len(fl) > 4:
                say(u"    %s  →  %d個の話数フォルダ (%s ほか)"
                    % (f, len(fl), u" / ".join(fl[:3])))
            else:
                say(u"    %s  →  %s" % (f, u" / ".join(fl)))
    if ambiguous:
        say(u"同じ名前が複数のフォルダにあるため、決められない指定があります:")
        for f in sorted(ambiguous):
            say(u"    %s  → 「無職転生 第11話/%s」のようにフォルダ名も書いてください" % (f, f))

    soto_tsukatta = set()

    def _usable1(items, hiroi):
        out = []
        for f in items:
            if f.startswith(u"@") or f.startswith(u"#"):
                if _match(f[1:].strip() if f.startswith(u"@") else f, hiroi):
                    out.append(f)
            elif f in known:
                out.append(f)
        return out

    def usable(items):
        """実際に絵が見つかる指定だけを残す。

        当たらない #/@ をそのまま返すと、その文字列が画像名として
        割り当て表に書かれてしまい、書き出しのときに止まる。
        ここで捨てて、既定の絵に回す。

        まずは対象話数の中だけで探す。1つも見つからなかったときに限り、
        話数の外まで広げる。広げたかどうかは2つめの戻り値で返す。
        """
        out = _usable1(items, False)
        if out:
            return out
        hirogeta = _usable1(items, True)
        for f in hirogeta:
            soto_tsukatta.add(f)
        return hirogeta

    def usable_hiroi(items):
        """usable が話数の外まで広げたかどうか。"""
        return not _usable1(items, False) and bool(_usable1(items, True))

    if usable(default):
        pool_default = usable(default)
    elif cur["rank"]:
        pool_default = _order([k for k in images if _in_focus(k)]) or images
        if not OSUSUME[0]:
            say(u"どれにも当たらなかった場面は、対象話数の絵を順に使います。")
    else:
        pool_default = images
    for f in usable(default):
        if f.startswith(u"@"):
            fols = set(k.split(u"/")[0] for k in _match(f[1:].strip()) if u"/" in k)
            if len(fols) > 3:
                say(u"注意: どれにも当たらなかった場面の指定 %s が %d個の話数フォルダに"
                    u"当たります。1つの話数に絞ることをおすすめします。" % (f, len(fols)))
    naoshita = [0]
    kaoganai = [0]

    zenin = [0]
    ichibu = [0]
    ninzu = [0]
    tarazu = []

    def utsuru_ninzu(w2):
        u"""その絵に**何人まで**写っているか（カタログの人数のタグ）。

        タグ一覧.txt の「人数」は 人物なし / 一人 / 二人 / 大勢 の4つ。
        """
        if u"大勢" in w2:
            return 3
        if u"二人" in w2:
            return 2
        if u"一人" in w2:
            return 1
        return 0                  # 人物なし、または人数のタグが無い


    def zenin_no_e(names, ima, ima_kazu=0, ima_w=None):
        u"""名前の人が**できるだけ多く**写っている絵を、対象話数の中から探す。

        ■ 「全員か、さもなくば今のまま」では取りこぼす（2026-10-23）

        v168 は「全員写っている絵」だけを探し、無ければ今のままにしていた。
        3人の名前が出ている文で、いまの絵が1人・別の絵が2人なら、
        **2人の絵のほうが本人の決めごとに近い。**
        全員の絵が無いことを理由に 1人の絵を残すのは、ただの取りこぼし。

        ■ **人数のタグも見る**（2026-10-23・v169 の採点から）

        v169 の採点で「人が足りない」が 17か所 出た。中身を分けると
        はっきり2種類あった。

            **一人**の絵を当てていた   9か所  023 038 050 058 066 070 079 111 153
            **二人/大勢**の絵だった    8か所  164 016 018 028 031 078 090 187

        後ろの8か所は、絵には**ちゃんと2人写っている。**
        カタログが2人目の名前を書いていないだけ（「二人 ロキシー 青髪…」の
        ように、人数は二人なのに名前が1つしか無い）。これは絵の選び方では
        なくカタログ側の抜けなので、ここでは直せない。

        けれど前の9か所は**一人しか写っていない絵**で、
        2人の名前が出ている文には**原理的に合わない。**
        全員そろった絵が無いからといって、一人の絵で止まる理由は無い。
        **せめて人数の合う絵（二人／大勢）に替える。**

        だから順位はこうする（上が強い）。

            ① 名前が写っている人数が多い
            ② 人数のタグが、セリフの人数に近い（一人の絵より二人の絵）
            ③ まだ使っていない

        ①が同じなら②で選ぶ。**いまの絵より①②が良くならないなら None**
        （無理に変えない ── それは別の壊れ方になる）。

        戻り値: (絵, その絵に写っている名前の人数)
        """
        hoshii = []
        for c in names:
            hoshii.append([c] + ONAJI_HITO.get(c, []))
        hoshii_n = len(hoshii)

        def yosa(w2, kazu):
            u"""①名前の人数 ②人数のタグの近さ（大きいほど良い）"""
            return (kazu, min(utsuru_ninzu(w2), hoshii_n))

        ima_yosa = yosa(ima_w or set(), ima_kazu)
        erabi, erabi_ten = None, None
        for k in images:
            if k == ima or u"/" not in k:
                continue
            if base_fols and k.split(u"/")[0] not in base_fols:
                continue
            d2 = cat.get(k)
            if not d2:
                continue
            w2 = set(d2.split())
            if any(x in w2 for x in DAME):
                continue
            kazu = sum(1 for mi in hoshii if any(x in w2 for x in mi))
            y = yosa(w2, kazu)
            if y <= ima_yosa:
                continue          # いまの絵より良くならないなら、意味が無い
            if tsukai.get(k, 0) >= jougen:
                continue
            # 良い順。同じなら使っていない絵を先に。
            ten = (-y[0], -y[1], tsukai.get(k, 0))
            if erabi is None or ten < erabi_ten:
                erabi, erabi_ten = k, ten
                if kazu == hoshii_n and tsukai.get(k, 0) == 0:
                    break         # 全員写っていて、まだ使っていない。これで良い
        return erabi, (-erabi_ten[0] if erabi else 0)

    def naoshi(pick, tx):
        """人ちがいの絵を選び直す。

        ただし画像プランにファイル名で直接書いた絵は、人が見て選んだもの。
        カタログの人物判定より本人の指定が上なので、触らない。
        """
        if pick in tebiki:
            return pick
        d0 = cat.get(pick)
        if not d0:
            return pick
        w = set(d0.split())
        names = [c for c in uniq(CHARACTERS) if c in tx]
        if not names:
            return pick

        def utsuru(ww, c):
            return any(x in ww for x in [c] + ONAJI_HITO.get(c, []))

        # ■ **名前が2人以上なら、全員写っている絵を先に探す**（2026-10-23）
        #
        # 本人の言葉（何度目かの指摘）:
        #   > せめて音声や字幕で出てくる登場人物と画像に載っている人物くらい
        #   > 合わせてください。これはマストです。
        #
        # ここは「**名前のうち誰か1人**でも写っていれば合格」だった。
        # そのせいで
        #   「ルーデウスはロキシーと結婚しているんですね。」
        #    → ルーデウスと男2人の絵（ロキシーが居ない）
        #   「ヒトガミいわく、ルーデウスとロキシーのその子供が、」
        #    → ロキシーだけの絵（ヒトガミもルーデウスも居ない）
        # が通っていた。採点も同じ線なので「ちゃんと合っていそう」と出る。
        #
        # 2人以上の名前が出ている文では、**全員写っている絵**を先に探す。
        # 無ければ今までどおり（1人でも写っていればそのまま）。
        # 絵が無いのに無理に変えることはしない。
        iru = [c for c in names if utsuru(w, c)]
        if len(names) >= 2 and len(iru) < len(names):
            zen, zen_kazu = zenin_no_e(names, pick, len(iru), w)
            if zen:
                naoshita[0] += 1
                if zen_kazu >= len(names):
                    zenin[0] += 1
                elif zen_kazu > len(iru):
                    ichibu[0] += 1
                else:
                    # 名前の人数は増えないが、**人数のタグが合う絵**に替えた
                    # （一人の絵 → 二人の絵。上の注記の 9か所がこれ）
                    ninzu[0] += 1
                return zen
            # 名前の組み合わせの絵が、対象話数に1枚も無い。
            # **無理に変えない**が、黙らない（絵を増やすか話数を足せば直る）。
            # いまの絵が「一人」なら、それは**原理的に合わない**ので分けて数える。
            tarazu.append((tuple(names), tuple(iru), utsuru_ninzu(w)))
        if iru:
            return pick                          # 合っている
        hoka = [c for c in uniq(CHARACTERS) if c in w]
        # ■ **誰も写っていない絵で止めない**（2026-10-23・v170 の採点から）
        #
        #   [184] 「ヒトガミの目的は、」 → 絵の中: **人物なし**
        #   → 人ちがい: セリフは【ヒトガミ】／絵にその人はいません
        #
        # ここは「誰も写っていないなら、そのまま」で**即座に返していた。**
        # 「別人の顔より、誰も写っていない絵のほうがまし」という理屈だが、
        # それは**その人の絵が1枚も無いとき**の話で、
        # 探す前に諦める理由にはならない。第13話にはヒトガミの絵がある。
        #
        # 下の「名前で探す」をまず通し、見つからなければ最後の
        # 「誰も写っていない絵」へ落ちる（そこは前と同じ道）。
        # 名前で探して駄目なら pick に戻るので、悪くなることはない。
        #
        # 選び直すときは、かならず対象話数の中から探す。
        # (ここを忘れると、他の期の絵を拾ってきてしまう)
        cur["fols"] = base_fols
        cur["rank"] = dict((f, i) for i, f in enumerate(base_fols))
        for c in names:
            keys = [u"#" + c] + [u"#" + x for x in ONAJI_HITO.get(c, [])] \
                   + [u"#" + x for x in MITAME.get(c, [])]
            for key in keys:
                if _match(key):
                    naoshita[0] += 1
                    return resolve(key)
        # その人の絵が、この章の話数に1枚も無いとき。
        #
        # ここで諦めると「ここにロキシーがいました。」に
        # シルフィエットの顔が出たままになる（実際に3か所残った）。
        # **別人の顔より、誰も写っていない絵のほうがましなので、**
        # 同じ話数の中から「ほかの人が写っていない絵」に替える。
        # それも無ければ、そのときは諦める。
        if not hoka:
            # もとの絵にも誰も写っていない。**ここで替えても良くならない。**
            # （名前で探す道は上で通したが、見つからなかった）
            return pick
        for k in images:
            if u"/" not in k or k.split(u"/")[0] not in cur["rank"]:
                continue
            w2 = setsumei(cat, k)
            if not w2 or any(x in w2 for x in DAME):
                continue
            if any(c in w2 for c in uniq(CHARACTERS)):
                continue              # 誰かが写っている絵は、ここでは使わない
            if tsukai.get(k, 0) >= jougen:
                continue
            naoshita[0] += 1
            kaoganai[0] += 1
            return k
        return pick

    out, d = [], 0
    hit, carried, namae = 0, 0, 0
    prev_rule = None
    new_sentence = True
    # 規則の選び方。
    #   ① 画像プランにファイル名で直接書いた規則（手で選んだ絵）を先に見る
    #   ② 次に、当たった規則のうち「いちばん長いキー」のものを使う
    # ②が要るのは、「、」をまたいで文をまとめるようになったため。
    # 1つのセリフに複数の規則が当たるので、「先に書いた行」ではなく
    # 「より細かく言い当てている行」を選ばないと、短いキーが後の文まで拾う。
    # (例: 「この時」が「この時点で、彼はもう老人に…」まで拾ってしまう)
    te_rules = [r for r in rules
                if any(not (f.startswith(u"#") or f.startswith(u"@")) for f in r[1])]
    auto_rules = [r for r in rules if r not in te_rules]

    def erabu(tx):
        for r in te_rules:
            if any(k in tx for k in r[0]):
                return r
        best, blen = None, -1
        for r in auto_rules:
            for k in r[0]:
                if k in tx and len(k) > blen:
                    best, blen = r, len(k)
        return best

    # 章ごとの「アニメ何話か」を、スロット番号に落とす。
    #
    # 画面表示_○○.txt の 章の行の4列目。ここが書いてあれば、その章の間は
    # 既定の話数をそれに差し替えます。画像プランに @@話数 が書いてある行は
    # そちらが勝つので、手で決めたものは今までどおり優先されます。
    shou_kiri = {}
    sakuhin_nai = []          # 作品フォルダが無い章 (題, 4列目)
    if chaps:
        tsukatta = set()
        for (key, title, eps) in chaps:
            if not eps:
                continue
            for i, (_s2, _d2, t2) in enumerate(slots):
                if i not in tsukatta and key in t2:
                    fs = resolve_focus(eps)
                    tsukatta.add(i)
                    # 作品の章は、鍵の当たった字幕ではなく**その文の頭**から（shou_atama）
                    i = shou_atama([x[2] for x in slots], i, title)
                    if fs:
                        shou_kiri[i] = (title, fs)
                    elif not any(fol_code(e) for e in eps):
                        # ■ 作品フォルダの回で、その作品のフォルダが無い
                        #   （2026-11-11・本人のログ）
                        #
                        # 前はここで何もしなかったので、**前の章の作品の絵**と
                        # **カタログ全体から借りた絵**が出ていた。ラブコメの動画に
                        # ゆびさきと恋々 41枚・乙女ゲー世界 39枚・エヴァ 20枚。
                        # 掲示板には「黙って他の作品から借りてくることはありません」
                        # と書いてあるのに、借りていた。
                        #
                        # 別の作品の絵を出すくらいなら、**何も出さない。**
                        # 章の区切りだけ覚えておき、あとで無地の絵に置きかえる。
                        # （話数フォルダ＝無職転生の回は今までどおり。
                        #   近い話数から借りるのが正しいので、ここには来ない）
                        shou_kiri[i] = (title, [])
                        sakuhin_nai.append((title, list(eps)))
                    else:
                        say(u"  章「%s」の話数が見つかりません: %s"
                            % (title.replace(u"\\N", u" "), u", ".join(eps)))
                    tsukatta.add(i)
                    break
        if shou_kiri and not OSUSUME[0]:
            say(u"章ごとの話数: %d章ぶんを使います（画面表示の4列目）"
                % len(shou_kiri))

    ima_base = list(base_fols)
    shou_tsukatta = []
    for idx, (_st, _du, tx) in enumerate(slots):
        if idx in shou_kiri:
            title, fs = shou_kiri[idx]
            ima_base = fs
            cur["shou"] = shou_namae(title)
            shou_tsukatta.append((title, fs))
        base_fols = ima_base
        cur["tx"] = tx          # 絵を借りるとき、誰のセリフかを見るため
        cur["idx"] = idx        # 前後の文を読むため
        # **この字幕が誰の話か**を1回だけ求めて覚える（並び順で毎回使う）。
        # 別名（老デウス＝ルーデウス、シルフィ＝フィッツ）と、
        # カタログに名前が無い人の見た目も入れておく。
        mina = set()
        try:
            for c in hito_jun(idx, tx):
                mina.add(c)
                mina.update(ONAJI_HITO.get(c, []))
                mina.update(MITAME.get(c, []))
        except Exception:
            pass
        cur["hito"] = mina
        pick = None
        r = erabu(tx)
        if r is not None:
            want = r[3] if len(r) > 3 else []
            fols = resolve_focus(want) if want else base_fols
            cur["fols"] = fols
            cur["rank"] = dict((f, i) for i, f in enumerate(fols))
            if want:
                used_focus.add(u" / ".join(fols) if fols else u"(見つからず)")
            ok = usable(r[1])
            if ok:
                # ■ 章の外へ出る前に、章の中で人を合わせる（2026-10-14）
                #
                # 本人の採点で「ひどい」の多くが**同じ1枚**だった。
                #
                #   無職転生Ⅲ 第10話/001_…  … 16回
                #   「二人 金髪 少年少女 鎧 剣 アップ」
                #   → 話数ちがい・人ちがい（セリフはヒトガミやロキシー）
                #
                # 前の直し（最後の逃げ道を karu() に通す）は効かなかった。
                # 本人のログは **213枚が直接一致** ＝ 札は当たっていて、
                # 最後の逃げ道まで来ていなかったからである。
                #
                # 本当の道はこちら。`usable` は章の中で1枚も見つからないと
                # **全部の話数へ広げる**。すると `#アップ` のような
                # ざっくりした札が、章の外の絵に当たってしまう。
                #
                # **章の中で人が合う絵のほうが、章の外で札が合う絵より良い。**
                # 本人の言う「せめて登場人物くらいは合わせて」はこれ。
                if usable_hiroi(r[1]):
                    cur["fols"] = fols
                    cur["rank"] = dict((f, i) for i, f in enumerate(fols))
                    kari = karu()
                    if kari:
                        pick = kari
                        hit += 1
                        prev_rule = r
                if pick is None:
                    pick = resolve(ok[r[2] % len(ok)])
                    r[2] += 1
                    hit += 1
                    prev_rule = r
        # 誰の話かを**前後の文から**読んで、その人の絵にする。
        #
        # ■ 前は「その行に名前が出ていたら」だけだった（2026-10-10）
        #
        # 本人のログは `0枚がセリフの人名から`。つまりこの道は
        # 一度も通っていなかった。名前が入っていない字幕
        # 「この子供には名前があって、」「ララといいます。」「それが、」
        # では誰も見つからず、前の絵の引き継ぎか既定の絵に落ちていた。
        # 本人はその3枚とも手で直している（22・23・26番）。
        if pick is None:
            for c in hito_fuda(slots, idx, bun_oboe):
                f = u"#" + c
                cur["fols"] = base_fols
                cur["rank"] = dict((f2, i2) for i2, f2 in enumerate(base_fols))
                if _match(f):
                    pick = resolve(f)
                    namae += 1
                    break
        if pick is None and not new_sentence and prev_rule:
            want = prev_rule[3] if len(prev_rule) > 3 else []
            fols = resolve_focus(want) if want else base_fols
            cur["fols"] = fols
            cur["rank"] = dict((f, i) for i, f in enumerate(fols))
            ok = usable(prev_rule[1])
            if ok:
                # 同じ文の続きでも、絵は次のものに進める。
                # (前と同じ番号にすると、句読点で割った意味が無くなる)
                pick = resolve(ok[prev_rule[2] % len(ok)])
                prev_rule[2] += 1
                carried += 1
        # おすすめ紹介の回は、文の続きでも前の絵を引き継がない（2026-11-17）。
        # タグの行を使わない回なので、ここで引き継ぐと1文ずっと同じ絵になる
        # （本人の型は魅力も締めも1文。試しで 121枚が引き継ぎになり、絵の種類が 214→198 に減った）。
        # 下の「対象話数の絵を順に」へ落として、字幕ごとにその作品の次の絵へ進める。
        if pick is None and not new_sentence and out and not OSUSUME[0]:
            pick = out[-1]
            carried += 1
        if pick is None:
            cur["fols"] = base_fols
            cur["rank"] = dict((f, i) for i, f in enumerate(base_fols))
            # ■ 固定の「既定の絵」より先に、章の話数から借りる
            #   （2026-10-13・本人の採点から）
            #
            # 本人の採点で「ひどい」21件のうち12件が、**同じ1枚**だった。
            #
            #   無職転生Ⅲ 第10話/001_…  … 12回
            #   → 話数ちがい・人ちがい（セリフはヒトガミ／絵は金髪の二人）
            #
            # 画像プランの `*`（既定）が1枚しか無いので、どの指定にも
            # 当たらなかった20種類の行が**全部その1枚**に落ちていた。
            # karu() は章の話数の中から、人を見て、上限未満の絵を借りる。
            # 既定の絵は、それでも見つからないときだけ。
            pick = karu()
            if pick is None:
                pick = resolve(pool_default[d % len(pool_default)])
                d += 1
            prev_rule = None
        # セリフに人の名前が出ているのに、選ばれた絵に「別の人」が写っている
        # ときだけ、その人の絵に選び直す。誰も写っていない絵はそのまま。
        pick = naoshi(pick, tx)
        out.append(pick)
        oboeru(pick)
        t = tx.rstrip()
        new_sentence = (not t) or t[-1] in u"。！？"
    # --- 最後に、章の話数から外れた絵を引き戻す ---
    #
    # 章ごとに話数を決めても、まだ 14か所が別の話数の絵になっていた。
    # 「ですが、」のような文で、前の行の絵をそのまま引き継いだり、
    # 章の中に当たる絵が無くて外へ探しに行ったりしたもの。
    #
    # ここでもう一度、その章の話数の中から選び直す。
    # セリフに人の名前があれば、その人が写っている絵を先に探す。
    # 見つからなければ、そのままにする（無理に変えない）。
    hikimodoshi = 0
    if shou_kiri:
        ima2 = list(base_fols)
        for idx in range(len(out)):
            if idx in shou_kiri:
                ima2 = shou_kiri[idx][1]
            img = out[idx]
            if not ima2 or not img or u"/" not in img:
                continue
            if img in tebiki:
                continue      # 手で選んだ絵。話数の外でもそのまま使う
            if img.split(u"/")[0] in ima2:
                continue                      # もう合っている
            tx2 = slots[idx][2]
            cur["idx"], cur["tx"] = idx, tx2
            hoshii2 = hito_jun(idx, tx2)
            dewa2 = []
            for c in hoshii2:
                dewa2.extend([c] + ONAJI_HITO.get(c, []) + MITAME.get(c, []))
            erabi = None
            for k in images:
                if u"/" not in k or k.split(u"/")[0] not in ima2:
                    continue
                w3 = setsumei(catalog, k)
                if not w3 or any(x in w3 for x in DAME):
                    continue
                # ここは全部決まったあとなので「最近つかった」は見ない。
                # 見てしまうと、引き戻せるのに引き戻せないものが残る。
                if tsukai.get(k, 0) >= jougen:
                    continue
                if k == out[idx - 1] if idx else False:
                    continue              # 直前と同じ絵にはしない
                if dewa2:
                    if any(x in w3 for x in dewa2):
                        erabi = k
                        break
                elif erabi is None:
                    erabi = k
            if erabi:
                tsukai[out[idx]] = max(0, tsukai.get(out[idx], 1) - 1)
                out[idx] = erabi
                tsukai[erabi] = tsukai.get(erabi, 0) + 1
                hikimodoshi += 1

    # ■ 作品フォルダの回は、**その作品の絵しか出さない**（2026-11-11・本人のログ）
    #
    # おすすめ紹介の絵には、1枚ごとの説明（画像カタログ）がまだ無い。
    # 本人のログ:「絵 12961枚のうち 12961枚には説明が1行もありません」。
    # 説明が無いと #穏やか も #室内 も当たらないので、道具は
    # 「対象話数の中に見つからず、他の話数から選びました」と言って
    # **話数マップの言葉が合う別の作品**へ出ていく。
    # 上の引き戻しも「説明のある絵」しか見ないので、戻せない。
    #
    # 無職転生の回なら「近い話数から借りる」は正しい。同じ作品だから。
    # **作品フォルダの回では、外へ出たら別の作品**になる。札が合わないことより、
    # 作品が違うことのほうがずっと悪い（本人の採点で「ひどい 207 か所」）。
    #
    #   その章のフォルダに**説明が1枚も無い**とき
    #       → 札は見ずに、そのフォルダの絵を**使っていない順・ばらけた順**に当てる
    #   その章の作品の**フォルダそのものが無い**とき
    #       → 無地の絵（MUJI）。別の作品の絵は出さない
    #
    # 説明のあるフォルダ（無職転生）は、この段を素通りする。
    sakuhin_modoshi, muji_kazu = 0, 0
    ichi_dake = set()       # フォルダに「1」しか無い作品（頭の1文のほかは無地）
    if shou_kiri:
        naka_cache = {}

        def naka_no_e(fols3):
            u"""そのフォルダの絵（公式画像と使用不可は除く）を、ばらけた順に。"""
            kk = u"|".join(fols3)
            if kk not in naka_cache:
                lst = [k for k in images
                       if u"/" in k and k.split(u"/")[0] in fols3
                       and not wa_koushiki(k)]
                naka_cache[kk] = (barakeru(sorted(lst, key=natkey)),
                                  any(setsumei(catalog, k) for k in lst))
            return naka_cache[kk]

        ima3 = list(moto_base)
        nai3 = False
        for idx in range(len(out)):
            if idx in shou_kiri:
                ima3 = shou_kiri[idx][1]
                nai3 = not ima3
            img = out[idx]
            if img in tebiki and not wa_koushiki(img):
                continue          # 手で選んだ絵・図表はそのまま
            # （公式画像は #公式 を読みかえた名前なので tebiki に入っているが、
            #   **別の作品の公式画像**がここへ流れてくることがある。手で選んだ絵ではない）
            if nai3:
                if img != MUJI:
                    tsukai[img] = max(0, tsukai.get(img, 1) - 1)
                    out[idx] = MUJI
                    muji_kazu += 1
                continue
            if not ima3 or not img or u"/" not in img:
                continue
            lst3, setsumei_ari = naka_no_e(ima3)
            if not lst3 and not setsumei_ari:
                # ■ フォルダはあるのに「1」しか無い（2026-11-18・本人の v197 のログ）
                #   IS のフォルダに「1」の1枚だけが入り、頭の1文のほかは**前の行の絵（ニセコイ）**の
                #   ままになっていた（「別の作品の絵が 14枚」）。使える絵が無いので無地にする。
                #   作品の頭の1文の「1」は、このあとの段で入る。
                #   素通りさせるのは**その章の作品の**「1」だけ。別の作品の「1」を残すと、あとの
                #   「1 は頭だけ」の段がそれを**その絵の作品の**別の絵に替えてしまう（㉚ の ④ で見つけた）
                if img != MUJI and not (wa_koushiki(img) and img.split(u"/")[0] in ima3):
                    tsukai[img] = max(0, tsukai.get(img, 1) - 1)
                    out[idx] = MUJI
                    muji_kazu += 1
                    ichi_dake.add(u" / ".join(ima3))
                continue
            if img.split(u"/")[0] in ima3:
                continue          # もうその作品の絵
            if setsumei_ari:
                continue          # 説明のあるフォルダは上の引き戻しの持ち場
            mae3 = out[idx - 1] if idx else None
            ato3 = out[idx + 1] if idx + 1 < len(out) else None
            kouho3 = [k for k in lst3 if k != mae3 and k != ato3] or lst3
            erabi3 = min(kouho3, key=lambda k: (tsukai.get(k, 0), lst3.index(k)))
            tsukai[img] = max(0, tsukai.get(img, 1) - 1)
            out[idx] = erabi3
            tsukai[erabi3] = tsukai.get(erabi3, 0) + 1
            sakuhin_modoshi += 1
        for k in [k for k, v in tsukai.items() if v <= 0]:
            del tsukai[k]

    # ■ 公式画像（1）は、作品の頭の1文のためだけ（2026-11-16・本人の指定）
    #
    #   > はじめにの章ですが…その画像の中で「1」という名前で保存した画像が多く
    #   > 使われています。この画像は各アニメ紹介の最初のみしか使わないようにしてください。
    #
    #   どのフォルダも名前順だと「1.jpg」が先頭に来る（0002.jpg より前）。
    #   説明の無い絵をタグで探すと、**まだ使っていない先頭の1枚**＝公式画像が
    #   はじめにの章で作品の数だけ出ていた。作品の頭の1文（daiji_basho）以外では
    #   公式画像を使わず、同じフォルダの別の絵に替える。
    #   本人が 差し替え.txt（入れ替え表）で選んだ公式画像は、このあとで当たるので消えない。
    # ■ おすすめ紹介の回の「1」と、はじめに・おわりに（2026-11-18・本人の画面）
    #
    #   > 作品紹介に入っていない最初の章で、まだ「1」の画像が使われているので修正してください。
    #   > あと、アマガミSSの紹介にて、最初の導入ところが「1」の画像が使われていないので、
    #   > 他もあれば修正してください。
    #
    #   ① 作品の頭の1文の「1」は、画像プランの言葉ではなく**その章の作品フォルダ**から入れる。
    #      画像プランは「当たった中でいちばん長い言葉」が勝ち、同じ言葉なら上の行が勝つ。
    #      「制作はクローバーワークス」は青ブタ・ホリミヤ・着せ恋・薫る花の4作品にあり、
    #      どの作品の頭でも**最初の作品（青ブタ）の行**が当たっていた。青ブタの「1」は
    #      別の作品の絵として外され、ふつうの絵に替わる ── 同じ制作会社の2本目以降
    #      （ホリミヤ・着せ恋・アマガミSS・僕ヤバ・さくら荘・薫る花）で「1」が抜けた。
    #   ② はじめに・おわりに（＊全作品）は、紹介する作品から1枚ずつ順に出す。
    #      画像プランのはじめにの区切りが「@@話数 ニセコイ」だったので、ニセコイの絵だけで
    #      埋まっていた（「1」も入りやすかった）。「1」は使わない。
    # ■ 挨拶も はじめに の順番に入れる・となりの字幕に同じ絵を続けない（2026-11-20・本人のスマホの画面）
    #
    #   > 最初の紹介にて、二つの字幕が連続して同じ画像が使われているので、ここを別々の画像を
    #   > 使うようにしてください。
    #
    #   No.1「どうもこんにちわ、かさです。」と No.2「今回の動画の内容は、」が同じニセコイの絵だった。
    #   はじめにの章は「今回の動画の内容は」から始まる（画面表示.txt）ので、その前の挨拶は**どの章にも
    #   入らず**ふつうの当て方でニセコイの先頭の絵になり、はじめにの順番もニセコイの先頭から数え始めて
    #   同じ絵が2回続いた。③ 最初の章より前（挨拶）は、最初の章が ＊全作品 なら はじめに と同じに数える
    #   （挨拶に「1」が当たっていても数える。「1」は手で書いた絵と同じ扱い＝tebiki なので、前は飛ばしていた）。
    #   ④ そのうえで、となり合う字幕が同じ絵・**同じ場面の絵**なら、うしろをその作品の別の絵に替える。
    #   本人の絵は録画から切り出したコマで、**名前の並びが隣のコマは同じ場面＝見た目が同じ**。本人の回と同じ
    #   台本・画像プランで再現すると、挨拶はニセコイ/113・はじめにの1行目はニセコイ/100（別のファイルで
    #   名前が隣）だった。だから「同じフォルダで名前の並びが2つ以内」も同じ絵と数える。
    #   （作品の頭の1文の公式画像と、画像プランに手で書いた絵はそのまま。替えられる絵が無ければそのまま）
    kou_ire, maze, tonari = 0, 0, 0
    if OSUSUME[0] and chaps:
        _rw0 = [(slots[j][1], out[j], slots[j][2]) for j in range(len(out))]
        _ep0 = dict((t, eps) for (_k, t, eps) in chaps)
        for _d in daiji_basho(_rw0, chaps):
            _fs = resolve_focus(_ep0.get(_d[2]) or [])
            _k = koushiki_e(_fs, images) if _fs else None
            if not _k:
                continue
            for j in range(_d[0], _d[1] + 1):
                if out[j] in tebiki and not wa_koushiki(out[j]):
                    continue          # 画像プランに手で書いた絵はそのまま
                if out[j] != _k:
                    tsukai[out[j]] = max(0, tsukai.get(out[j], 1) - 1)
                    out[j] = _k
                    tsukai[_k] = tsukai.get(_k, 0) + 1
                    kou_ire += 1
        _shou0 = shou_no_wasuu(_rw0, chaps)
        _hajime = next((x for x in _shou0 if x), u"")
        if u" / " in _hajime:
            for j in range(len(_shou0)):
                if _shou0[j]:
                    break
                _shou0[j] = _hajime          # ③ 挨拶は はじめに と同じに数える
        _pools, _ichi = {}, {}
        _mae_sh, _jun = None, 0
        for j in range(len(out)):
            sh = _shou0[j]
            if u" / " not in sh:
                _mae_sh = None
                continue
            if sh != _mae_sh:
                _mae_sh, _jun = sh, 0
            if (out[j] in tebiki and not wa_koushiki(out[j])) or not (slots[j][2] or u"").strip():
                continue
            sakuhin_l = sh.split(u" / ")
            for _n in range(len(sakuhin_l)):
                na0 = sakuhin_l[(_jun + _n) % len(sakuhin_l)]
                if na0 not in _pools:
                    _f0 = resolve_focus([na0])
                    _pools[na0] = barakeru(sorted(
                        [k for k in images if u"/" in k and k.rsplit(u"/", 1)[0] in _f0
                         and not wa_koushiki(k)], key=natkey))
                if _pools[na0]:
                    _i0 = _ichi.get(na0, 0)
                    e0 = _pools[na0][_i0 % len(_pools[na0])]
                    _ichi[na0] = _i0 + 1
                    if out[j] != e0:
                        tsukai[out[j]] = max(0, tsukai.get(out[j], 1) - 1)
                        out[j] = e0
                        tsukai[e0] = tsukai.get(e0, 0) + 1
                    maze += 1
                    _jun = (_jun + _n + 1) % len(sakuhin_l)
                    break
    kou_kae = 0
    if any(wa_koushiki(x) for x in out):
        yurusu = {}
        if chaps:
            _rw = [(slots[j][1], out[j], slots[j][2]) for j in range(len(out))]
            _ep = dict((t, eps) for (_k, t, eps) in chaps)
            for _d in daiji_basho(_rw, chaps):
                _fs = resolve_focus(_ep.get(_d[2]) or [])
                for j in range(_d[0], _d[1] + 1):
                    yurusu[j] = _fs
        for idx in range(len(out)):
            img = out[idx]
            # 作品の頭の1文でも、**その作品の**公式画像のときだけ残す
            # （フォルダの無い作品の頭に、となりの作品の公式画像が流れてきた）
            if not wa_koushiki(img) or img.rsplit(u"/", 1)[0] in yurusu.get(idx, ()):
                continue
            fol3 = img.rsplit(u"/", 1)[0]
            mae3 = out[idx - 1] if idx else None
            ato3 = out[idx + 1] if idx + 1 < len(out) else None
            hoka = [k for k in images if k.rsplit(u"/", 1)[0] == fol3
                    and not wa_koushiki(k) and k not in (mae3, ato3)]
            if idx in yurusu and not yurusu[idx]:
                hoka = [MUJI]       # その作品のフォルダが無い。別の作品の絵は出さない
            if not hoka and OSUSUME[0]:
                hoka = [MUJI]       # フォルダに「1」しか無い（IS・2026-11-18）。「1」は頭の1文だけ
            if not hoka:
                continue
            hoka = barakeru(sorted(hoka, key=natkey))
            erabi4 = min(hoka, key=lambda k: (tsukai.get(k, 0), hoka.index(k)))
            tsukai[img] = max(0, tsukai.get(img, 1) - 1)
            out[idx] = erabi4
            tsukai[erabi4] = tsukai.get(erabi4, 0) + 1
            kou_kae += 1
        for k in [k for k, v in tsukai.items() if v <= 0]:
            del tsukai[k]
    # ■ 本人の選び直しから学んだ当て方（2026-11-21・本人「変更した内容を蓄積して…精度を高めて欲しい」）
    #
    #   本人がスマホで選び直した絵は、ほぼ「その字幕に出てくる人が写っている絵」だった。本人の選び.txt から
    #   「この絵には誰が写っているか」を覚え（manabi_shiru）、1作品の章の字幕ごとに
    #     ① 出てくる人が全員写っている絵 ② 一部が写っている絵（どちらもまだ使っていない絵）を先に当てる
    #     ③ 人の出ない字幕で、いまの絵が「外されて一度も選ばれていない絵」なら、ほかの絵（選ばれたことのある絵が先）に替える
    #   作品の頭の公式画像・画像プランに手で書いた絵・はじめに/おわりに・別の作品には触らない。
    #   差し替え.txt（本人が手で選んだ絵）はこのあとで当たるので、そちらが勝つ。
    manabi_kae, manabi_oboe = 0, 0
    if OSUSUME[0] and MANABI[0] and shou_kiri:
        fol_of = [None] * len(out)
        _cur = None
        for idx in range(len(out)):
            if idx in shou_kiri:
                _cur = shou_kiri[idx][1]
            fol_of[idx] = _cur[0] if (_cur and len(_cur) == 1) else None
        _buf = {}
        for idx in range(len(out)):
            if fol_of[idx]:
                _buf.setdefault(fol_of[idx], []).append(slots[idx][2] or u"")
        _paras, _pfol = [], []
        for _f, _txs in _buf.items():
            for _b in re.split(u"(?<=。)", u"".join(_txs)):
                if _b.strip():
                    _paras.append(_b.strip())
                    _pfol.append(_f)
        _jisho = hito_jisho(_paras, _pfol)
        _utsuru, _yoi, _dame = manabi_shiru(MANABI[0], _jisho)
        manabi_oboe = len(_utsuru)
        _rwm = [(slots[j][1], out[j], slots[j][2]) for j in range(len(out))]
        _djm = set()
        for _d in (daiji_basho(_rwm, chaps) if chaps else []):
            _djm.update(range(_d[0], _d[1] + 1))
        _fimg = {}
        for k in images:
            if u"/" in k and not wa_koushiki(k):
                _fimg.setdefault(k.split(u"/")[0], []).append(k)

        def _te(idx, img):
            u"""その字幕に、画像プランの行（言葉が字幕に入っている行）で手で書いた絵か。
            名前だけ見ると、手で書いた絵が機械で別の所にも入ったとき、そこまで触れなくなる"""
            t = slots[idx][2] or u""
            return any(img in r[1] and any(w in t for w in r[0]) for r in rules)

        def _kaeru(idx, k):
            tsukai[out[idx]] = max(0, tsukai.get(out[idx], 1) - 1)
            out[idx] = k
            tsukai[k] = tsukai.get(k, 0) + 1

        def _taisho(idx):
            u"""当て直してよい字幕なら (作品フォルダ, 出てくる人)。だめなら None"""
            f, img = fol_of[idx], out[idx]
            if not f or idx in _djm or img == MUJI or u"/" not in img or _te(idx, img):
                return None
            return f, hito_no_ji(slots[idx][2], _jisho.get(f, {}))

        # 0回目: 人の出ない字幕にいる「人を覚えた絵」は、いったん外す（人の出る字幕に先に回す。
        #        残れば 2回目でその字幕に戻す）
        _modosu = {}
        for idx in range(len(out)):
            ta = _taisho(idx)
            if ta and not ta[1] and out[idx] in _utsuru:
                _modosu[idx] = out[idx]
                tsukai[out[idx]] = max(0, tsukai.get(out[idx], 1) - 1)
        for _nen in (1, 2):        # 1回目: 人の出る字幕 / 2回目: 人の出ない字幕
            for idx in range(len(out)):
                ta = _taisho(idx)
                if not ta or bool(ta[1]) != (_nen == 1):
                    continue
                f, hito = ta
                img = out[idx]
                if idx in _modosu:
                    if tsukai.get(img, 0) == 0:
                        tsukai[img] = 1          # 人の出る字幕に取られなかったので、そのまま戻す
                        if img not in _dame:
                            continue
                    else:
                        tsukai[img] = tsukai.get(img, 0) + 1    # 取られた（_kaeru で 1 減らすぶん）
                aki = [k for k in _fimg.get(f, []) if tsukai.get(k, 0) == 0 and k != img]
                if hito:
                    def _ten(k):
                        u = _utsuru.get(k, set())
                        return (2 if hito <= u else (1 if hito & u else 0))
                    ima = (_ten(img), img not in _dame)
                    if not aki:
                        continue
                    best = max(aki, key=lambda k: (_ten(k), k not in _dame,
                                                   -len(_utsuru.get(k, set()) - hito), -_fimg[f].index(k)))
                    if (_ten(best), best not in _dame) > ima:
                        _kaeru(idx, best)
                        manabi_kae += 1
                elif img in _dame or (idx in _modosu and tsukai.get(img, 0) > 1):
                    yoi2 = [k for k in aki if k not in _dame and k not in _utsuru] or \
                        [k for k in aki if k not in _dame]
                    if yoi2:
                        best = max(yoi2, key=lambda k: (k in _yoi, -_fimg[f].index(k)))
                        _kaeru(idx, best)
                        manabi_kae += 1
        for k in [k for k, v in tsukai.items() if v <= 0]:
            del tsukai[k]
        say(u"本人の選びから: %d か所を名前の合う絵・使える絵に替えました（覚えた絵 %d枚・本人の選び直し %d 行）"
            % (manabi_kae, manabi_oboe, len(MANABI[0])))

    if OSUSUME[0] and len(out) > 1:
        # ④ となり合う字幕に同じ絵・同じ場面の絵を続けない（上の注記）
        _rw4 = [(slots[j][1], out[j], slots[j][2]) for j in range(len(out))]
        _dj4 = set()
        for _d in (daiji_basho(_rw4, chaps) if chaps else []):
            _dj4.update(range(_d[0], _d[1] + 1))
        _nr4 = {}

        def _ichi4(k):
            f = k.rsplit(u"/", 1)[0]
            if f not in _nr4:
                _nr4[f] = dict((x, i) for i, x in enumerate(
                    sorted([x for x in images if x.rsplit(u"/", 1)[0] == f], key=natkey)))
            return _nr4[f].get(k)

        def _onaji4(a, b):
            u"""同じ絵か、同じフォルダで名前の並びが2つ以内（続きのコマ＝同じ場面）。公式画像は同じ絵だけ。"""
            if not a or not b:
                return False
            if a == b:
                return True
            if (u"/" not in a or u"/" not in b or wa_koushiki(a) or wa_koushiki(b)
                    or a.rsplit(u"/", 1)[0] != b.rsplit(u"/", 1)[0]):
                return False
            ia, ib = _ichi4(a), _ichi4(b)
            return ia is not None and ib is not None and abs(ia - ib) <= 2

        for j in range(1, len(out)):
            img = out[j]
            if (img == MUJI or u"/" not in img or img.startswith(u"@@")
                    or j in _dj4 or img in tebiki or not _onaji4(img, out[j - 1])):
                continue
            fol4 = img.rsplit(u"/", 1)[0]
            ato4 = out[j + 1] if j + 1 < len(out) else None
            hoka = [k for k in images if k.rsplit(u"/", 1)[0] == fol4
                    and not wa_koushiki(k) and not _onaji4(k, out[j - 1]) and not _onaji4(k, ato4)]
            if not hoka:
                continue
            hoka = barakeru(sorted(hoka, key=natkey))
            e4 = min(hoka, key=lambda k: (tsukai.get(k, 0), hoka.index(k)))
            tsukai[img] = max(0, tsukai.get(img, 1) - 1)
            out[j] = e4
            tsukai[e4] = tsukai.get(e4, 0) + 1
            tonari += 1
        for k in [k for k, v in tsukai.items() if v <= 0]:
            del tsukai[k]

    if not OSUSUME[0]:
        say(u"画像プランを使いました: %d枚が直接一致 / %d枚がセリフの人名から / "
            u"%d枚が同じ文から引き継ぎ / 全%d枚"
            % (hit, namae, carried, len(slots)))
    if kou_kae:
        say(u"公式画像（1）は作品の頭の1文だけにしました。ほかの所 %d枚を同じ作品の別の絵に"
            u"替えています" % kou_kae)
    if kou_ire:
        say(u"作品の頭の1文 %d枚に、その章の作品の「1」を入れました"
            u"（同じ制作会社の作品で、別の作品の「1」を引いていた所を含みます）" % kou_ire)
    if maze:
        say(u"はじめに・おわりに の %d枚は、紹介する作品から1枚ずつ順に出しています" % maze)
    if tonari:
        say(u"となり合う字幕が同じ絵・同じ場面の絵（名前が隣のコマ）だった %d か所を、"
            u"その作品の別の場面の絵に替えました" % tonari)
    if sakuhin_modoshi and not OSUSUME[0]:   # おすすめ紹介の回は、ここが当て方そのもの
        say(u"別の作品へ出ていた絵を %d枚 その章の作品の中へ戻しました"
            u"（その作品の絵に1枚ごとの説明が無いので、札は見ずに順に当てています。"
            u"札まで合わせたいときは「8 画像をぜんぶ見てもらう」）" % sakuhin_modoshi)
    if ichi_dake:
        say(u"")
        say(u"⚠ **フォルダに「1」しか入っていない作品が %d つあります。** 作品の頭の1文には「1」を出し、"
            u"そのほかは無地にしました（別の作品の絵は出しません）:" % len(ichi_dake))
        for f3 in sorted(ichi_dake):
            say(u"    %s  ← このフォルダに、「1」のほかの絵を入れてください" % f3)
        say(u"")
    if sakuhin_nai:
        say(u"")
        say(u"⚠ **作品のフォルダが無い章が %d つあります。** 別の作品の絵は出さず、"
            u"その章は無地にしました（%d枚）:" % (len(sakuhin_nai), muji_kazu))
        for (t3, e3) in sakuhin_nai:
            say(u"    %s  ← 画像フォルダに「%s」を作って絵を入れてください"
                % (t3.replace(u"\\N", u" "), u" / ".join(e3)))
        say(u"  入れたら「2 動画だけ作る」で、その章だけ絵が入ります。")
        say(u"")
    if hikimodoshi:
        say(u"章の話数から外れていた絵を %d枚 その章の中に引き戻しました"
            % hikimodoshi)
    if naoshita[0]:
        say(u"人ちがいだった絵を %d枚 選び直しました" % naoshita[0])
    if zenin[0]:
        say(u"  うち %d枚は、**名前の人が全員写っている絵**に替えました"
            u"（本人の指定・必ず）" % zenin[0])
    if ichibu[0]:
        say(u"  うち %d枚は、全員の絵が無いので**いまより多く写っている絵**に"
            u"替えました（1人→2人など）" % ichibu[0])
    if ninzu[0]:
        say(u"  うち %d枚は、**人数の合う絵**に替えました"
            u"（一人の絵 → 二人／大勢の絵。2人の名前が出ている文に"
            u"一人の絵は原理的に合わないため）" % ninzu[0])
    if tarazu:
        from collections import Counter as _Cnt
        kumi = _Cnt(x[0] for x in tarazu)
        say(u"  ⚠ 名前の人が**全員そろった絵が1枚も無い**組み合わせが %d か所"
            u"あります（絵を増やすか、使ってよい話数を足せば直ります）:"
            % len(tarazu))
        for (ks, n3) in kumi.most_common(6):
            say(u"      %s … %d か所" % (u"＋".join(ks), n3))
        hitori_nokori = [x for x in tarazu if x[2] == 1]
        if hitori_nokori:
            say(u"      このうち %d か所は**一人の絵のまま**です"
                u"（人数の合う絵も対象話数にありません）。"
                u"話数を足すか、絵を増やしてください。" % len(hitori_nokori))
    if kaoganai[0]:
        say(u"  うち %d枚は、その人の絵がこの話数に無いので"
            u"「誰も写っていない絵」にしました" % kaoganai[0])
    kasane = sorted(((v, k) for k, v in tsukai.items() if v > jougen), reverse=True)
    say(u"同じ絵は %d回まで。いちばん使った絵 %d回 / 使った絵の種類 %d"
        % (jougen, max(tsukai.values()) if tsukai else 0, len(tsukai)))
    if afure[0]:
        say(u"  候補が足りず %d枚は上限を超えました。絵を増やすか、"
            u"画像プランの候補(カンマ区切り)を増やすと直ります。" % afure[0])
        for (v, k) in kasane[:5]:
            say(u"    %d回  %s" % (v, k))
    # どの話数の絵をどれだけ使ったかを出す。
    # 1つの話数に偏っていたら、その場で気づけるようにするため。
    tally = {}
    for k in out:
        f = k.split(u"/")[0] if u"/" in k else u"(図表)"
        tally[f] = tally.get(f, 0) + 1
    order = sorted(tally.items(), key=lambda x: (-x[1], natkey(x[0])))
    say(u"%s: %d種類" % (u"使った作品" if OSUSUME[0] else u"使った話数", len(order)))
    for f, n in order[:8]:
        say(u"    %-24s %3d枚  (%.0f%%)" % (f, n, 100.0 * n / max(1, len(out))))
    if len(order) > 8:
        say(u"    ほか %d種類" % (len(order) - 8))
    # 1つの話数の解説動画なら、その話数に偏っているのが正しい。
    # 偏りを責めるのは、対象話数の先頭に書いた話数ではないときだけ。
    if order and order[0][1] > len(out) * 0.5:
        atama = moto_base[0] if moto_base else None
        if order[0][0] != atama:
            say(u"⚠ %s に %.0f%% が偏っています。画像プランの指定を見直してください。"
                % (order[0][0], 100.0 * order[0][1] / len(out)))
    if used_focus and not OSUSUME[0]:
        say(u"段落ごとの対象話数: %d通り" % len(used_focus))
    if OSUSUME[0]:
        via_wide, via_ep = set(), set()     # タグは使っていない回。知らせることが無い
    if via_wide:
        say(u"次の指定は対象話数の中に見つからず、他の話数から選びました:")
        for k in sorted(via_wide):
            say(u"    " + k)
    if via_ep:
        say(u"このうち次の指定は、1枚ごとの説明が無いので「話数まるごと」から選びました。")
        say(u"絵をぴったり合わせたいときは、その話数の一覧シートを出して送ってください:")
        for k in sorted(via_ep):
            say(u"    " + k)
    return out


# ■ 挨拶は必ずこの人の絵（2026-10-19・本人の指定）
#
#   > 「どうもこんにちわかさです。」の毎回の挨拶の部分だけは
#   >  必ずロキシーの画像をあてるようにしてください
#
# 当て方.txt にも規則として書いたが、タグが当たらないこともある。
# 「必ず」なので、最後にここで押さえる。
# **番号では書かない。** 本人のカタログはこちらに無いので、
# 3-05-035 のような番号を書くと、絵が入れ替わった日に黙って空振りする。
# 人物ルールで「その人が写っている」と分かっている絵から選ぶ。
AISATSU = (u"どうもこんにちは", u"どうもこんにちわ", u"かさです")
AISATSU_HITO = [u"ロキシー"]


def aisatsu_pin(slots, picked, catalog, images, focus=None):
    u"""挨拶の字幕に、必ず AISATSU_HITO の絵を当てる。

    戻り値 (絵の並び, 当て直した数, 挨拶の字幕の数, 困りごと)
    """
    hito = AISATSU_HITO[0]
    kazu = sum(1 for (_s, _d, tx) in slots
               if any(x in (tx or u"") for x in AISATSU))
    if not kazu:
        return picked, 0, 0, u""
    if not catalog or len(picked) != len(slots):
        return picked, 0, kazu, u"カタログが無いので押さえられません"
    kouho = [k for k in images if hito in (catalog.get(k) or u"")]
    if not kouho:
        return picked, 0, kazu, u"カタログに「%s」の絵が1枚もありません" % hito

    def tokuten(k):
        setsu = catalog.get(k) or u""
        p = 0
        if focus and any(f in k for f in focus):
            p -= 8                      # まず対象話数の中から
        if u"一人" in setsu:
            p -= 2                      # 顔がはっきり分かるもの
        if u"アップ" in setsu:
            p -= 1
        if u"使用不可" in setsu:
            p += 50                     # 文字入り・実写は最後
        return (p, natkey(k))

    kouho.sort(key=tokuten)
    out, n = list(picked), 0
    for i, (_st, _du, tx) in enumerate(slots):
        if not any(x in (tx or u"") for x in AISATSU):
            continue
        if hito in (catalog.get(out[i]) or u""):
            continue                    # もう当たっている
        out[i] = kouho[n % len(kouho)]
        n += 1
    return out, n, kazu, u""


def write_danraku_tsukurikata(folder):
    u"""段落ごとに「時刻をどう作ったか」を書き出す（2026-10-20）

    本人の「同じところでずれる」を3回読みちがえた。
    どの仕組みが置いた切れ目なのかが、どこにも出ていなかったのが原因。
    これを 確認用/ずれ.txt と並べれば、**悪い所の犯人が一目で決まる。**
    """
    if not DANRAKU_TSUKURIKATA:
        return 0
    gyou = [u"# 段落ごとの「時刻の作り方」",
            u"#",
            u"# 確認用/ずれ.txt の悪い時刻を、この表の「開始〜終わり」で探してください。",
            u"# その段落の作り方が、ずれの原因です。",
            u"#   境目  … 段落のつなぎ目をどう決めたか",
            u"#            突き合わせ(測った) … 1行ずつの音声と merged.wav を照合",
            u"#            寄せ(見当→無音)    … 文字数の見当を近くの無音へ寄せた",
            u"#   中    … その段落の中の文の切れ目をどう決めたか",
            u"#            実測で割った      … その段落の音声の「間」で割った",
            u"#            **文字数で割った** … 当てずっぽう。ここが怪しい",
            u"",
            u"番号\t開始\t終わり\t境目\t中\t先頭のセリフ"]
    moji = 0
    for (gi, a0, b0, sa, na, tx) in DANRAKU_TSUKURIKATA:
        if u"文字数" in na:
            moji += 1
        gyou.append(u"%d\t%d:%05.2f\t%d:%05.2f\t%s\t%s\t%s"
                    % (gi, int(a0) // 60, a0 % 60, int(b0) // 60, b0 % 60,
                       sa, na, tx))
    try:
        if not os.path.isdir(folder):
            os.makedirs(folder)
        io.open(os.path.join(folder, u"時刻の作り方.txt"), "w",
                encoding="utf-8", newline="\r\n").write(u"\r\n".join(gyou) + u"\r\n")
    except Exception:
        return 0
    return moji


def write_jikoku_kuwashiku(folder, slots, sils=None, ikari=None):
    u"""**字幕1枚ずつ**、その時刻がどう決まったかを書き出す（2026-10-21）

    ■ 段落ごとでは足りなかった（本人の指摘から）

    前の版は段落 54個の表だった。本人の ずれ.txt は「5:23」のような
    **字幕の時刻**で並ぶので、段落の表では
    「その段落が実測か文字数か」までしか分からない。
    実際に本人の回では 54段落すべてが「実測」と出ていて、
    **ログは「ぜんぶ実測で割れています」と言い、何も指せなかった。**

    ここでは1枚ずつ、次の2つを並べる。

      作り方 … 段落の境目 / 文の頭 / 「、」の切れ目
      位置   … **間の右端 / 間の中（右端でない） / 声の中**

    位置がいちばん大事。本人の道具(ずれ実測.py)はこう測るので、

        moto = 字幕の開始 + 0.12秒 ＝ その字幕の声が出るはずの時刻
        c    = 次の声が実際に出た時刻（無音の終わり）

    **「間の右端」にある字幕はずれ 0.00、「間の中」にあるものは
    右端までの距離がそのままずれになる。**
    だから「間の中」と出た行が、ずれ.txt の悪い行とそのまま重なる。
    """
    if not slots:
        return 0
    ma = sorted((a, b) for (a, b) in (sils or []) if b > a)
    ik = sorted(ikari or [])

    def basho(t):
        u"""その時刻は、間のどこにあるか。"""
        for (a, b) in ma:
            if a - 0.02 <= t <= b + 0.02:
                migi = max(a + 0.02, b - LEAD)
                if t >= migi - 0.06:
                    return u"間の右端", 0.0
                return u"間の中", migi - t
        return u"**声の中**", 0.0

    # 段落の境目（LEAD を引いた値で入っている）
    def danraku_ka(t):
        return any(abs(t - x) <= 0.06 for x in (JIKKOKU_KUGIRI or []))

    gyou = [u"# 字幕1枚ずつの「時刻の作り方」",
            u"#",
            u"# 確認用/ずれ.txt の悪い時刻を、この表の「開始」で引いてください。",
            u"#",
            u"#  作り方  段落の境目 … 1行ずつの音声と merged.wav を突き合わせた所",
            u"#          文の頭     … その段落の中の「。」の切れ目",
            u"#          「、」     … 文の中の「、」の切れ目",
            u"#  位置    間の右端   … 次の声が出る 0.12秒前。**ずれ 0.00 になる所**",
            u"#          間の中     … 間には入っているが右端でない。",
            u"#                       「右端まで」の秒数が、そのままずれになる",
            u"#          **声の中** … 声の途中で切り替わっている。台本側の問題",
            u"",
            u"番号\t開始\t作り方\t位置\t右端まで\tセリフ"]
    kazu = {u"間の右端": 0, u"間の中": 0, u"**声の中**": 0}
    mae_kuten = True
    for i, (st, _du, tx) in enumerate(slots):
        t = st + LEAD
        b, nokori = basho(t)
        kazu[b] = kazu.get(b, 0) + 1
        if danraku_ka(st):
            tsukuri = u"段落の境目"
        elif mae_kuten:
            tsukuri = u"文の頭"
        else:
            tsukuri = u"「、」"
        gyou.append(u"%03d\t%d:%05.2f\t%s\t%s\t%s\t%s"
                    % (i + 1, int(st) // 60, st % 60, tsukuri, b,
                       (u"%.2f秒" % nokori) if nokori > 0.005 else u"",
                       (tx or u"").replace(u"\t", u" ")[:60]))
        mae_kuten = (tx or u"").strip().endswith((u"。", u"！", u"？"))
    gyou.insert(11, u"# いまの中身: 間の右端 %d枚 / 間の中 %d枚 / 声の中 %d枚"
                % (kazu.get(u"間の右端", 0), kazu.get(u"間の中", 0),
                   kazu.get(u"**声の中**", 0)))
    try:
        if not os.path.isdir(folder):
            os.makedirs(folder)
        io.open(os.path.join(folder, u"時刻の作り方_字幕ごと.txt"), "w",
                encoding="utf-8", newline="\r\n").write(u"\r\n".join(gyou) + u"\r\n")
    except Exception:
        return 0
    return kazu.get(u"間の中", 0) + kazu.get(u"**声の中**", 0)


def write_plan(path, slots, images, fingerprint=u""):
    with io.open(path, "w", encoding="utf-8-sig", newline="") as f:
        f.write(u"# format: %d\r\n" % PLAN_FORMAT)
        if fingerprint:
            f.write(u"# inputs: %s\r\n" % fingerprint)
        f.write(u"# 画像の割り当て表です。5列目(画像)を書き換えると、その絵に差し替わります。\r\n")
        f.write(u"# 5列目には短い番号(例 3-11-056)を書いても通ります。期-話-通し番号です。\r\n")
        f.write(u"# 3列目(尺)を書き換えると長さが変わります。開始とmm:ssは表示用なので直さなくて大丈夫です。\r\n")
        f.write(u"# 行を消すとその分だけ前の絵が伸びます。保存したら「スライドショー動画にする.bat」をもう一度実行してください。\r\n")
        f.write(u"No\t開始\t尺\tmm:ss\t画像\tセリフ\t絵の番号\r\n")
        for i, (st, du, tx) in enumerate(slots):
            img = images[i] if len(images) == len(slots) else images[i % len(images)]
            f.write(u"%d\t%.2f\t%.2f\t%s\t%s\t%s\t%s\r\n"
                    % (i + 1, st, du, mmss(st), img,
                       tx.replace(u"\t", u" "), img_code(img)))


# 絵の決め方そのものの版。**決め方を変えたら必ず1つ上げること。**
#
# 指紋は設定ファイルの中身しか見ていなかったので、こちらが
# make_slideshow.py の決め方を直しても、設定が同じなら
# 前の割り当て表がそのまま使われ、直したことが効かなかった。
# （「同じ話数の中から別の絵を借りる」を入れた回が、まるまる空振りした）
WARIATE_BAN = 9


def kime_kata_shirushi():
    u"""絵の決め方・時刻の決め方のソースそのものの印。

    ■ なぜ要るか（v129 がまるごと空振りした）

    指紋は「設定ファイルの中身」＋「手で上げる WARIATE_BAN」だけを見ていた。
    字幕と音声のずれを直して v129 を出したのに、本人の画面では何も変わらず
    「画像の部分の間がすべてずれている」ままだった。
    採点の1行目がそれを言っていた。

        時刻表: ⑥ 前回の割り当て表をそのまま使用

    設定は何も変えていないので指紋が一致し、**前の（ずれたままの）割り当て表が
    そのまま使われ、直した時刻の計算が一度も走らなかった。**
    WARIATE_BAN を上げ忘れたせいだが、「忘れないようにする」では同じことが起きる。
    （同じ穴に2回落ちている。1回目は絵の借り方を直したとき）

    ■ 直し方：手で上げるのをやめて、中身そのものを見る

    決め方を書いてある関数のソースを、そのまま MD5 にする。
    こちらが1文字でも直せば印が変わり、割り当て表は必ず作り直される。
    上げ忘れようがない。
    """
    # ■ 字幕を割る所が入っていなかった（2026-10-08・3回目の空振り）
    #
    # 本人の第6回を v144 で作り直してもらったら、こう出た。
    #
    #     既存の割り当て表を使います
    #     ⑥ 前回の割り当て表をそのまま使用
    #
    # ＝ **直した処理が1行も動かず、前回の表をそのまま使っていた。**
    # 数字(2.08秒・47枚・18%)が前回と完全に同じだったのはそのため。
    #
    # ここに並べる関数だけが指紋に入る。
    # 字幕をどこで割るか（refine_cues / split_by_kuten / split_text_by_time）
    # と、1行ずつの音声から長さを測る所は**入っていなかった**。
    # 時刻を決めているのは、この並びと同じくらいそちらなのに。
    #
    # 「忘れないようにする」では同じ穴に落ちる（これで3回目）。
    # **時刻に関わる関数は、ここに全部並べる。**
    # ■ 選ぶのをやめた（2026-10-08・3回目の空振りのあと）
    #
    # ここは「決め方の関数」を手で並べて、そのソースだけを見ていた。
    # 本人の第6回を v144 で作り直してもらったら、こう出た。
    #
    #     既存の割り当て表を使います
    #     ⑥ 前回の割り当て表をそのまま使用
    #
    # ＝ **直した処理が1行も動かず、前回の表をそのまま使われていた。**
    # 数字(2.08秒・47枚・18%)が前回と1桁も違わなかったのはそのため。
    # 字幕をどこで割るか（refine_cues / split_by_kuten / split_text_by_time）は
    # **並びに入っていなかった**。時刻を決めているのはそこなのに。
    #
    # 並べ忘れは3回起きた。選ぶかぎり4回目が起きる。
    # **このファイル全体を見る。** 関係ない所を直したときも作り直しになるが、
    # 作り直しは数分、ずれた動画は本人との往復1回ぶん。くらべるまでもない。
    import inspect
    h = hashlib.md5()
    try:
        h.update(inspect.getsource(sys.modules[__name__]).encode("utf-8"))
        return h.hexdigest()[:10]
    except Exception:
        pass
    # ファイル全体が読めないときだけ、主な関数のソースで代用する
    for f in (kugiri_awase, koma_awase, timeline_from_parts_srt,
              place_in_chunk, assign_images,
              refine_cues, split_by_kuten, split_text_by_time,
              koe_to_awaseru, jissoku_wariai, wav_no_koe,
              jissoku_hikidashi, jissoku_hitotsu, jissoku_nagasa,
              kire_me_erabu, ma_ni_yoseru, mitsumori):
        try:
            h.update(inspect.getsource(f).encode("utf-8"))
        except Exception:
            return u"なし"
    return h.hexdigest()[:10]


def inputs_fingerprint(paths):
    u"""割り当ての元になったファイルの指紋を作る。

    前は「何行・何バイト」で見ていたが、それだと
    「同じ絵の上限 3 → 2」のように、字数の変わらない書きかえを
    見逃してしまい、設定を変えても割り当て表が作り直されなかった。
    いまは中身そのものを MD5 で見る。
    大きなファイル(音声など)は、頭と尻と大きさだけで足りる。
    """
    OOKII = 4 * 1024 * 1024
    parts = [u"ban%d" % WARIATE_BAN, u"kime:%s" % kime_kata_shirushi()]
    for p in paths:
        if not p:
            continue
        try:
            n = os.path.getsize(p)
            h = hashlib.md5()
            with io.open(p, "rb") as f:
                if n <= OOKII:
                    for blk in iter(lambda: f.read(1 << 20), b""):
                        h.update(blk)
                else:
                    h.update(f.read(1 << 20))
                    f.seek(max(0, n - (1 << 20)))
                    h.update(f.read(1 << 20))
            h.update(str(n).encode("ascii"))
            shirushi = h.hexdigest()[:10]
        except Exception:
            shirushi = u"なし"
        parts.append(u"%s:%s" % (os.path.basename(p), shirushi))
    return u" ".join(parts)

def plan_fingerprint_of(path):
    """割り当て表に書いてある指紋を読む(無ければ空)。"""
    try:
        for line in io.open(path, encoding="utf-8-sig", errors="replace"):
            m = re.match(u"^#\\s*inputs:\\s*(.+?)\\s*$", line.rstrip())
            if m:
                return m.group(1)
            if line.strip() and not line.lstrip().startswith(u"#"):
                break     # 中身の行に入ったら終わり。空行では止めない
    except Exception:
        pass
    return u""


def plan_format_of(path):
    """割り当て表の先頭にある書式番号を読む(分からなければ 0)。"""
    try:
        for line in io.open(path, encoding="utf-8-sig", errors="replace"):
            m = re.match(u"^#\\s*format:\\s*(\\d+)", line.strip())
            if m:
                return int(m.group(1))
            if line.strip() and not line.lstrip().startswith(u"#"):
                break
    except Exception:
        pass
    return 0


def plan_is_current(path):
    """割り当て表が、いまの書式で作られたものかどうか。"""
    return plan_format_of(path) == PLAN_FORMAT


def plan_is_outdated(path, sources):
    """画像プランなどを後から書き換えていたら、その名前を返す。

    割り当て表より新しいファイルがあれば、割り当てを作り直す合図にする。
    (画像割り当て.tsv を手で直した場合は、そちらのほうが新しくなるので
     作り直さない ＝ 手直しは消えない)
    """
    try:
        t = os.path.getmtime(path)
    except Exception:
        return None
    for src in sources:
        try:
            if src and os.path.exists(src) and os.path.getmtime(src) > t + 1:
                return src
        except Exception:
            pass
    return None


def read_plan(path):
    rows = []
    for line in io.open(path, encoding="utf-8-sig", errors="replace").read().replace("\r\n", "\n").split("\n"):
        if not line.strip() or line.startswith(u"#"):
            continue
        c = line.split(u"\t")
        if len(c) < 5 or c[0].strip() == u"No":
            continue
        try:
            du = float(c[2])
        except ValueError:
            continue
        img = c[4].strip()
        if du > 0.05 and img:
            rows.append((du, img, c[5].strip() if len(c) > 5 else u""))
    if not rows:
        die(u"割り当て表を読めませんでした: " + path)
    return rows


# ---------------------------------------------------------------- 描画
def unicode_bool(v):
    u"""「はい/いいえ」を真偽に直す。"""
    return unicode(v).strip() not in (u"いいえ", u"なし", u"0", u"off", u"OFF", u"False") \
        if str is bytes else \
        str(v).strip() not in (u"いいえ", u"なし", u"0", u"off", u"OFF", u"False")


PAN_MUKI = (u"左へ", u"右へ", u"上へ", u"下へ")


def pan_kesan(w, h, kakudai, nagai_byou, hayasa_bai=0.75):
    u"""横にも縦にも動かせる量と、その速さを決める。

    ■ 4方向を同じ速さ・同じ距離にする

    1.10倍にすると、余りは 横 192px・縦 108px と**ちがう**。
    方向ごとに距離を変えると、縦のときだけ速く見えてしまうので、
    **小さいほう（縦の 108px）を全部の方向の距離にそろえる。**
    こうすれば、どの方向でも同じ速さ・同じ距離になり、
    どの方向でも端が切れない。

      動く距離 = min(横の余り, 縦の余り)
      速さ     = 動く距離 ÷ いちばん長い尺 × 動きの速さ

    戻り値 (動く距離, 速さ, 横の余り, 縦の余り)
    """
    yoko = int(round(w * (kakudai - 1.0))); yoko -= yoko % 2
    tate = int(round(h * (kakudai - 1.0))); tate -= tate % 2
    kyori = min(yoko, tate)
    if kyori <= 0 or nagai_byou <= 0:
        return 0, 0.0, yoko, tate
    bai = max(0.05, min(1.0, hayasa_bai))
    return kyori, kyori / float(nagai_byou) * bai, yoko, tate


def pan_muki(i, mae_muki):
    u"""その絵をどの方向に動かすか。

    同じ方向が続くと「まだ動いている」ように見えてくどいので、
    直前とちがう方向から選ぶ。
    番号から決めるので、作り直しても同じ結果になる（毎回変わらない）。
    """
    import hashlib
    nokori = [m for m in PAN_MUKI if m != mae_muki] or list(PAN_MUKI)
    tane = hashlib.md5((u"pan%d" % i).encode("utf-8")).hexdigest()
    return nokori[int(tane[:8], 16) % len(nokori)]


SASHIKAE = os.path.join(SONOTA_DIR, u"差し替え.txt")

SASHIKAE_ATAMA = u"""\ufeff# ─────────────────────────────────────────────
# 差し替え ─ 番号で絵を入れ替える
#
#   書式:  字幕の番号 <タブ> 絵の番号
#
#   例:
#     042\t3-13-007        ← 無職転生Ⅲ 第13話 の 007 の絵にする
#     209\t2-22-031        ← 無職転生Ⅱ 第22話 の 031 の絵にする
#
#   絵の番号は 期-話-通し番号 です。
#     1-09-005  … 無職転生   第9話  の 005
#     2-14-013  … 無職転生Ⅱ 第14話 の 013
#     3-11-056  … 無職転生Ⅲ 第11話 の 056
#   「3-11-56」「Ⅲ11-056」のように書いても通ります。
#
# 字幕の番号は 確認用/コマ一覧_01.png と 確認用/一覧.txt のものです。
# 絵の番号は、画像フォルダに入っている 一覧_01.png と 一覧.txt で見られます。
#   （無ければ「はじめる.bat」→ C で作れます）
#
# 昔の書き方（042\t無職転生Ⅲ 第13話/007 のようなファイル名の一部）も通ります。
#
# **ここに書いた絵は、話数の外でも、使いすぎでも、そのまま使われます。**
# 機械の判定より、本人が選んだものが上です。
#
# 直したら「はじめる.bat」→ 2 → 1 を実行するだけ。
# 台本も音声も作り直しません。
# ─────────────────────────────────────────────

"""


KOUHO_FILE = os.path.join(SONOTA_DIR, u"候補.txt")
OMAKASE = os.path.join(SONOTA_DIR, u"おまかせ.txt")
# ■ 番号だけの差し替えを、次の回でも正しい字幕に当てるための控え
#   （2026-10-23・本人の「字幕の長さが変わっているからそのまま使えない」）
#
# > 私が前割り当てたものとは字幕の長さが変わっていることから
# > そのまま使うとおかしいことになるため、そこは使わずに
# > すべてあなたが割り当ててください。
#
# 差し替え.txt の番号は 確認用/一覧.txt の番号で、**字幕の切り方が
# 変わると全部ずれる。** 本人は3列目に字幕の文を書けるが、26件ぜんぶに
# 書くのは重い。そこで**こちらが毎回、番号と字幕の文の控えを残す。**
#
# 次の回は、番号だけの行でも控えの文で留め直せる。
#   ・控えの文が今もある   → その字幕へ付いていく（番号が動いても合う）
#   ・控えの文がもう無い   → 切り方が変わって消えた。**番号は当てにならない
#                            ので使わない**（黙って隣に当てるより良い）
#   ・控えが無い回（初回） → 番号だけの行は**ぜんぶ使わない**。
#                            この回がまさにそれで、本人の指示どおりになる。
HIKAE = os.path.join(SONOTA_DIR, u"_番号の控え.txt")
# ■ 採点が「手で選んだ絵」を取りちがえないための控え（2026-10-23）
#
# miru_kekka.py は 差し替え.txt を直に読んで「ここは本人が選んだ絵だから
# 人ちがいでは責めない」としている。ところが上の仕組みで、番号だけの行は
# **使われないことがある。** そのまま採点すると、機械が当てた絵を
# 「本人が選んだ絵」として見逃す ── いちばん危ない嘘になる。
# だから**実際に当てた番号だけ**をこちらから渡す。
# （同じ判断を2か所に書かない。書けば必ず片方を直し忘れる）
TSUKATTA = os.path.join(SONOTA_DIR, u"_使った差し替え.txt")
# こちらが「必ず」と決めて押さえた絵（いまは挨拶だけ）。
# _使った差し替え.txt とは別にする ── あちらは採点が 差し替え.txt と
# かけ算するので、差し替え.txt に無い番号を足しても消えてしまう。
OSAETA = os.path.join(SONOTA_DIR, u"_押さえた絵.txt")
HIKAE_ATAMA = (u"# 差し替え.txt の番号を、次の回でも正しい字幕に当てるための控え。\n"
               u"# この回に 確認用/一覧.txt へ出した「番号」と「字幕の文」です。\n"
               u"# **消さないでください。** 消すと、番号だけの差し替えが\n"
               u"# 次の回から使われなくなります（間違った絵を当てないため）。\n")


def write_bangou_hikae(rows, ban):
    u"""この回の 番号 → 字幕の文 を控える。"""
    try:
        if not os.path.isdir(os.path.join(HERE, SONOTA_DIR)):
            os.makedirs(os.path.join(HERE, SONOTA_DIR))
        gyou = [HIKAE_ATAMA.rstrip(u"\n")]
        for no in sorted(ban):
            i = ban[no]
            if i >= len(rows):
                continue
            tx = u" ".join((rows[i][2] or u"").split())
            if tx:
                gyou.append(u"%d\t%s" % (no, tx))
        io.open(os.path.join(HERE, HIKAE), "w",
                encoding="utf-8-sig", newline="\r\n").write(
                u"\r\n".join(gyou) + u"\r\n")
        return len(gyou) - 1
    except Exception:
        return 0


def load_bangou_hikae():
    u"""前の回の控え。{番号: 字幕の文}"""
    out = {}
    path = os.path.join(HERE, HIKAE)
    if not os.path.exists(path):
        return out
    try:
        for line in io.open(path, encoding="utf-8-sig",
                            errors="replace").read() \
                .replace("\r\n", "\n").split("\n"):
            t = line.strip()
            if not t or t.startswith(u"#") or u"\t" not in t:
                continue
            a, b = t.split(u"\t", 1)
            try:
                out[int(a.strip())] = b.strip()
            except ValueError:
                continue
    except Exception:
        return {}
    return out


def load_kouho(path):
    u"""直す.py が出した候補の表。{(番号, 1〜6): 絵}

    本人が打つのは数字ひとつ。その数字をここで絵に戻す。
    """
    out = {}
    if not os.path.exists(path):
        return out
    for line in io.open(path, encoding="utf-8-sig", errors="replace").read() \
            .replace("\r\n", "\n").split("\n"):
        t = line.strip()
        if not t or t.startswith(u"#") or u"\t" not in t:
            continue
        a, b = t.split(u"\t", 1)
        m = re.match(r"^(\d+)-(\d+)$", a.strip())
        if m:
            out[(int(m.group(1)), int(m.group(2)))] = b.strip()
    return out


# ■ 字幕に出てくる人（2026-11-21・選び直しを学ぶ。docs/superpowers/specs/2026-11-21-選び直しを学ぶ-design.md）
#
#   本人がスマホで選び直した絵は、ほぼ「その字幕に出てくる人が写っている絵」だった。
#   おすすめ紹介の絵には説明が無いので、誰が写っているかは本人の選び直しから覚える。
#   その前に「字幕に誰が出てくるか」を台本から読む。本人の型のあらすじは
#   「物語は、…主人公、高須竜児と、…ヒロイン、逢坂大河が、…」の形（ラブコメ20選は20作品とも取れた）。
#   本人の決定の字幕は直す前の言い方「主人公の高校生、高須竜児と」なので、名前の前の「高校生、」も飛ばす。
#   名前は漢字かカタカナで始まり、ひらがなも入る（「四宮かぐや」）。立場の言葉（高校生・妹など）は名前にしない。
HITO_DE_NAI = set(u"高校生 中学生 小学生 大学生 少年 少女 青年 男子 女子 妹 兄 姉 弟 先輩 後輩 同級生 幼なじみ 彼女 彼 二人".split())
HITO_PAT = re.compile(u"(主人公|ヒロイン)(?:である|の|、)(?:(?:%s)(?:の|、))?"
                      u"([一-龥々ァ-ヶー][一-龥々ァ-ヶー・゠-ヿぁ-ん]{1,13}?)(?=が|と|を|に|から|の|、|たち|は|。)"
                      % u"|".join(sorted(HITO_DE_NAI, key=len, reverse=True)))


def hito_jisho(daihon_paras, shou_fol):
    u"""作品フォルダ → {"主人公": [正式名], "ヒロイン": [正式名], "yobi": {呼び名: 正式名}}。

    shou_fol[i] は段落 i の作品フォルダ（無ければ ""）。名前はあらすじ（「物語は」で始まる段落）から読み、
    呼び名は正式名の前後2文字以上のうち、**その章の台本に正式名の外で出てくるもの**だけ（1文字は使わない。
    「加藤恵」の「恵」は「恵まれた」に入る）。
    """
    out, naka = {}, {}
    for t, f in zip(daihon_paras, shou_fol):
        if not f:
            continue
        naka.setdefault(f, []).append(t or u"")
        d = out.setdefault(f, {u"主人公": [], u"ヒロイン": [], u"yobi": {}})
        if not (t or u"").startswith(u"物語は"):
            continue
        for m in HITO_PAT.finditer(t):
            if m.group(2) not in d[m.group(1)] and m.group(2) not in HITO_DE_NAI:
                d[m.group(1)].append(m.group(2))
    for f, d in out.items():
        zen = u"\n".join(naka.get(f, []))
        for nm in d[u"主人公"] + d[u"ヒロイン"]:
            soto = zen.replace(nm, u"")
            if u"・" in nm:
                kouho = [p for p in nm.split(u"・") if len(p) >= 2]
            else:
                kouho = ([nm[:k] for k in range(2, len(nm))] + [nm[-k:] for k in range(2, len(nm))])
            for c in kouho:
                # ひらがなで始まる呼び名は3文字以上だけ（「しろ」は「おもしろい」、「ぐや」も言葉の中に入る）
                if u"ぁ" <= c[0] <= u"ん" and len(c) < 3:
                    continue
                if c in soto and c not in d[u"yobi"]:
                    d[u"yobi"][c] = nm
    return out


def hito_no_ji(tx, ji):
    u"""字幕に出てくる人（正式名）。名前が1つでもあれば名前だけ。

    名前が無ければ「主人公」「ヒロイン」「二人」を ji の正式名に読みかえる（正式名が無いときは言葉のまま）。
    「高須竜児と、小さくて気の強いヒロイン、」の「ヒロイン」は次の字幕の人の説明なので、名前があるときは数えない。
    """
    tx = tx or u""
    ji = ji or {}
    na = set()
    for nm in (ji.get(u"主人公") or []) + (ji.get(u"ヒロイン") or []):
        if nm in tx:
            na.add(nm)
    for c, nm in (ji.get(u"yobi") or {}).items():
        if c in tx:
            na.add(nm)
    if na:
        return frozenset(na)

    def yaku(w):
        return (ji.get(w) or [w])[:1]
    if u"二人" in tx or u"ふたり" in tx:
        na.update(yaku(u"主人公") + yaku(u"ヒロイン"))
    if u"主人公" in tx:
        na.update(yaku(u"主人公"))
    if u"ヒロイン" in tx:
        na.update(yaku(u"ヒロイン"))
    return frozenset(na)


def manabi_yomu(path):
    u"""本人の選び.txt（掲示板の「修正を決定」がためた選び直し・全部の動画ぶん）を読む。

    1行 = 作品フォルダ<TAB>選んだ絵<TAB>機械の絵<TAB>字幕の文<TAB>動画<TAB>日時。
    無い・空・列が足りない行は飛ばす。戻り値は [{fol, e, mae, tx}]。
    """
    out = []
    try:
        lines = io.open(path, encoding="utf-8-sig").read().splitlines()
    except Exception:
        return out
    for ln in lines:
        if not ln.strip() or ln.startswith(u"#"):
            continue
        c = ln.split(u"\t")
        if len(c) < 4 or not c[0].strip() or not c[1].strip() or not c[3].strip():
            continue
        out.append({u"fol": c[0].strip(), u"e": c[1].strip(), u"mae": c[2].strip(), u"tx": c[3].strip()})
    return out


def manabi_shiru(recs, jisho):
    u"""選び直しから覚える。戻り値 (utsuru {絵: 写っている人}, yoi {選ばれたことのある絵}, dame {外されて一度も選ばれていない絵})。

    写っている人は、その絵を選んだ字幕に出てくる人（hito_no_ji。作品フォルダの中だけ）。
    """
    utsuru, yoi, mae = {}, set(), set()
    for r in recs or []:
        h = hito_no_ji(r[u"tx"], (jisho or {}).get(r[u"fol"], {}))
        if h:
            utsuru.setdefault(r[u"e"], set()).update(h)
        yoi.add(r[u"e"])
        if r.get(u"mae"):
            mae.add(r[u"mae"])
    return utsuru, yoi, mae - yoi


def moji_de_sagasu(hoshii, rows, ban, moto_no):
    u"""字幕の文から、いまそれがどの番号にいるかを探す。

    切り方が変わると、同じ文が
      ・そのまま残っている（一致）
      ・前後とくっついて長くなった（含まれる）
      ・さらに割られて短くなった（含む）
    のどれかになる。順に見て、だめなら None。
    同じ文が2か所にあるときは、**もとの番号に近いほう**を採る。
    """
    h = u" ".join((hoshii or u"").split())
    if not h:
        return None

    def naka(no):
        i = ban.get(no)
        if i is None or i >= len(rows):
            return u""
        return u" ".join((rows[i][2] or u"").split())

    # ■ 短い言葉で当てにいかない（2026-10-13・本人のログで誤爆した）
    #
    # 本人の 差し替え.txt の3列目に「老デウス」と入っていて、
    # それを字幕の文として「含まれる」で探したため、
    #   2番 → 1番「老デウスの歩んできた人生が、」
    # に移してしまった。**本人が書いたのは字幕ではなく絵の説明だった。**
    #
    # 字幕の文は普通もっと長い。ぴったり一致は長さを問わないが、
    # 「含まれる／含む」で当てにいくのは **8文字以上**のときだけにする。
    # 短い3列目は字幕ではないと見て、番号のまま当てる。
    nos = sorted(ban)
    atari = [no for no in nos if naka(no) == h]
    if atari:
        return min(atari, key=lambda no: (abs(no - moto_no), no))
    if disp_len(h) < 8:
        return None          # 短すぎる。字幕の文ではないと見る
    for shiken in (lambda t: t and h in t,
                   lambda t: t and t in h):
        atari = [no for no in nos if shiken(naka(no))]
        if atari:
            return min(atari, key=lambda no: (abs(no - moto_no), no))
    # ■ 語順だけ直した字幕（2026-11-21・本人「主人公の高校生」→「高校生の主人公」）
    #
    #   台本の言い回しを直すと、差し替え.txt の3列目（前の字幕の文）がいまの字幕と一致しなくなり、
    #   本人がスマホで選んだ絵（ラブコメ20選で7か所）が外れる。使っている字がまったく同じで
    #   並びだけが違う字幕は、同じ字幕と見る（句読点は見ない。8文字以上のときだけ）
    narabi = sorted(_norm_k(h))
    atari = [no for no in nos if naka(no) and sorted(_norm_k(naka(no))) == narabi]
    if atari:
        return min(atari, key=lambda no: (abs(no - moto_no), no))
    return None


# ------------------------------------------------ 入れ替え表（本人の指定・2026-11-15）
#
# > 最終的に画像を指定して修正する工程が必要かと思っています。
# > 画像のみを違うものに変更する工程を簡略化し楽にしたいので考えて提案してください。
#   → 「入れ替え表作って」
#
# 前のやり方（N の紙・差し替え.txt に番号）は、**絵に説明がある**前提で候補を出す。
# おすすめ紹介の絵には説明が無いので、候補が「0 か所」になっていた。
#
#   ① 動画を作ると 確認用/入れ替え表.html ができる（ブラウザで開く1枚）
#   ② 字幕ごとに「いまの絵」と「その章の作品フォルダの絵ぜんぶ」が並ぶ。押すだけ
#   ③ 保存 → ダウンロードに「入れ替え_<動画>.txt」
#   ④ はじめる.bat → 2 で、それを 差し替え.txt に**自動で取り込む**（動かさなくてよい）
#
# 取り込み先は 差し替え.txt ただ1つ。採点も 直す.py も今までどおりそこを見る
# （「手で選んだ絵」の置き場所を2か所にしない）。3列目に字幕の文を書くので、
# 字幕の切り方が変わっても付いていく。
TE_IDX = set()                  # 差し替え.txt で入れ替えた行（題字の画面が先に使う）
IREKAE_HTML = u"入れ替え表.html"
IREKAE_KIROKU = u"_取り込んだ入れ替え.txt"
IREKAE_TEMPLATE = u"""<!doctype html>
<html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>入れ替え表 ― @@題@@</title>
<style>
:root{--bg:#f6f6f4;--card:#fff;--ink:#161615;--ink2:#55554f;--ink3:#8b8b85;--line:#e2e2de;--acc:#1a5fd0;--pick:#e6efff;--te:#fff4d6;--ng:#b3261e}
@media (prefers-color-scheme:dark){:root{--bg:#121211;--card:#1c1c1b;--ink:#f0f0ec;--ink2:#bdbdb7;--ink3:#8a8a84;--line:#2e2e2b;--acc:#7fb0ff;--pick:#1b2a44;--te:#3a3218;--ng:#ff8a80}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.7 "Yu Gothic UI","Meiryo",system-ui,sans-serif}
header{position:sticky;top:0;z-index:5;background:var(--bg);border-bottom:1px solid var(--line);padding:14px 22px 12px}
h1{margin:0;font-size:20px}
.sub{color:var(--ink3);font-size:12.5px}
ol.how{margin:6px 0 8px;padding-left:20px;color:var(--ink2);font-size:13.5px}
.bar{display:flex;flex-wrap:wrap;gap:10px;align-items:center}
.bar .sp{flex:1}
button{font:inherit;cursor:pointer;border-radius:8px;border:1px solid var(--line);background:var(--card);color:var(--ink);padding:6px 14px}
button:hover{border-color:var(--ink3)}
button.pri{background:var(--acc);border-color:var(--acc);color:#fff;font-weight:700}
button:disabled{opacity:.4;cursor:default}
#cnt{font-weight:700}
main{padding:10px 22px 80px;display:flex;flex-direction:column;gap:8px}
.row{display:grid;grid-template-columns:64px 1fr 200px 22px 200px 150px;gap:12px;align-items:center;background:var(--card);border:1px solid var(--line);border-radius:10px;padding:8px 12px}
.row.picked{background:var(--pick);border-color:var(--acc)}
.row.hidden{display:none}
.no{font-size:22px;font-weight:700;color:var(--ink2);text-align:right;font-variant-numeric:tabular-nums}
.no small{display:block;font-size:11px;font-weight:400;color:var(--ink3)}
.tx{margin:0;font-size:14.5px}
.tag{display:inline-block;font-size:11px;border-radius:99px;padding:0 8px;margin-right:4px;border:1px solid var(--line);color:var(--ink2)}
.tag.te{background:var(--te)}
.tag.dj{border-color:var(--acc);color:var(--acc)}
figure{margin:0;width:200px;aspect-ratio:16/9;background:#000;border-radius:6px;overflow:hidden;display:flex;align-items:center;justify-content:center;color:#aaa;font-size:12px;position:relative}
figure img{width:100%;height:100%;object-fit:contain}
figure .lb{position:absolute;left:4px;top:3px;font-size:10.5px;background:rgba(0,0,0,.6);color:#fff;padding:0 5px;border-radius:4px}
.arrow{color:var(--ink3);text-align:center}
.btns{display:flex;flex-direction:column;gap:6px}
.note{font-size:12px;color:var(--ink3)}
#modal{position:fixed;inset:0;z-index:20;background:rgba(0,0,0,.6);display:flex;align-items:stretch;justify-content:center;padding:24px}
#modal[hidden]{display:none}
.sheet{background:var(--card);border-radius:12px;width:min(1400px,100%);display:flex;flex-direction:column;overflow:hidden}
.mh{display:flex;gap:12px;align-items:center;padding:12px 16px;border-bottom:1px solid var(--line)}
.mh .t{flex:1;font-weight:700}
.mh select{font:inherit;padding:4px 8px;border-radius:6px}
.grid{flex:1;overflow:auto;padding:14px;display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:12px;align-content:start}
.th{cursor:pointer;border:2px solid transparent;border-radius:8px;padding:3px;background:var(--bg)}
.th:hover{border-color:var(--ink3)}
.th.cur{border-color:var(--ink2)}
.th.sel{border-color:var(--acc);background:var(--pick)}
.th figure{width:100%}
.th .fn{font-size:11.5px;color:var(--ink3);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.fh{grid-column:1/-1;font-weight:700;margin-top:6px;border-bottom:1px solid var(--line)}
#toast{position:fixed;left:50%;bottom:22px;transform:translateX(-50%);background:var(--ink);color:var(--bg);padding:10px 18px;border-radius:10px;font-size:14px;max-width:90vw}
#toast[hidden]{display:none}
@media (max-width:900px){.row{grid-template-columns:48px 1fr;}.row figure,.row .arrow{grid-column:2}.btns{grid-column:2;flex-direction:row}}
</style></head><body>
<header>
  <h1>入れ替え表</h1>
  <div class="sub" id="sub"></div>
  <ol class="how">
    <li>替えたい字幕の <b>絵を選ぶ</b> を押して、使いたい絵を押します（その章の作品の絵が並びます）</li>
    <li>終わったら <b>保存</b>。「irekae.txt」がダウンロードに入ります（動かさなくて大丈夫です）</li>
    <li><b>はじめる.bat → 2</b>（動画だけ作る）。保存した選び方を読み込んで、その絵に入れ替えます</li>
  </ol>
  <div class="bar">
    <span id="cnt"></span>
    <label class="note"><input type="checkbox" id="only"> 選んだ所だけ見る</label>
    <span class="sp"></span>
    <button id="clear">全部取り消す</button>
    <button id="save" class="pri">保存</button>
  </div>
</header>
<main id="list"></main>
<div id="modal" hidden>
  <div class="sheet" role="dialog" aria-modal="true">
    <div class="mh"><div class="t" id="mt"></div><select id="mf"></select><button id="mclose">閉じる（Esc）</button></div>
    <div class="grid" id="mg"></div>
  </div>
</div>
<div id="toast" hidden></div>
<script>
const D = @@データ@@;
const KEY = "irekae:" + D.title + ":" + D.made;
let picks = {};
try { picks = JSON.parse(localStorage.getItem(KEY) || "{}") || {}; } catch(e) { picks = {}; }
const $ = (id) => document.getElementById(id);
const src = (k) => D.root + "/" + k.split("/").map(encodeURIComponent).join("/");
function keep(){ try { localStorage.setItem(KEY, JSON.stringify(picks)); } catch(e) {} }
function toast(t){ const e=$("toast"); e.textContent=t; e.hidden=false; clearTimeout(toast.h); toast.h=setTimeout(()=>{e.hidden=true;},6000); }
function el(tag, cls, txt){ const e=document.createElement(tag); if(cls) e.className=cls; if(txt!=null) e.textContent=txt; return e; }
function fig(u, lb){ const f=el("figure"); if(u){ const i=el("img"); i.loading="lazy"; i.src=u; i.alt=""; f.appendChild(i); } else { f.textContent="（絵なし）"; } if(lb){ f.appendChild(el("span","lb",lb)); } return f; }

$("sub").textContent = D.title + "　／　この表を作った時刻 " + D.made + "　／　字幕 " + D.rows.length + " 枚";

function render(){
  const L = $("list"); L.textContent = "";
  for (const r of D.rows){
    const box = el("div","row"); box.id = "r" + r.n[0];
    const no = el("div","no", r.n.length>1 ? (r.n[0] + "〜") : String(r.n[0]));
    no.appendChild(el("small",null,r.t)); box.appendChild(no);
    const meta = el("div");
    if (r.kind === "daiji") meta.appendChild(el("span","tag dj","作品の頭の画面"));
    if (r.te) meta.appendChild(el("span","tag te","手で選んだ絵"));
    meta.appendChild(el("p","tx", r.tx || (r.kind === "card" ? "（章のカード）" : "")));
    if (r.kind === "card") meta.appendChild(el("div","note","章のカードは入れ替えられません"));
    if (r.kind === "muji") meta.appendChild(el("div","note","この作品の絵のフォルダがありません。画像フォルダに作ると、ここに絵が並びます"));
    box.appendChild(meta);
    box.appendChild(fig(r.cur, "いま"));
    box.appendChild(el("div","arrow","→"));
    const p = picks[r.n[0]];
    if (p && p !== "-") box.appendChild(fig(src(p), "選んだ絵"));
    else if (p === "-") { const f = fig(null); f.textContent = "機械に任せる"; box.appendChild(f); }
    else { const f = fig(null); f.textContent = "そのまま"; box.appendChild(f); }
    const b = el("div","btns");
    if (r.kind !== "card" && D.chap[r.c] && D.chap[r.c].length){
      const bp = el("button","pri","絵を選ぶ"); bp.onclick = () => openPicker(r); b.appendChild(bp);
    }
    if (p){ const bu = el("button",null,"取り消す"); bu.onclick = () => { for (const n of r.n) delete picks[n]; keep(); render(); }; b.appendChild(bu); }
    if (r.te && !p){ const ba = el("button",null,"機械に任せる"); ba.title = "手で選んだ絵を外して、道具に選ばせます"; ba.onclick = () => { for (const n of r.n) picks[n] = "-"; keep(); render(); }; b.appendChild(ba); }
    box.appendChild(b);
    if (p) box.classList.add("picked");
    if ($("only").checked && !p) box.classList.add("hidden");
    L.appendChild(box);
  }
  const n = D.rows.filter(r => picks[r.n[0]]).length;
  $("cnt").textContent = "選んだ所 " + n + " か所";
  $("save").disabled = n === 0;
}

let cur = null;
function openPicker(r){
  cur = r;
  $("mt").textContent = (r.n.length>1 ? r.n[0]+"〜"+r.n[r.n.length-1] : r.n[0]) + "番　" + (r.tx || "");
  const fs = D.chap[r.c];
  const sel = $("mf"); sel.textContent = "";
  if (fs.length > 1){ const o = el("option",null,"すべての作品（" + fs.length + "）"); o.value = "-1"; sel.appendChild(o); }
  for (const fi of fs){ const o = el("option",null,D.fol[fi] + "（" + D.files[fi].length + "枚）"); o.value = String(fi); sel.appendChild(o); }
  const mine = r.curKey ? D.fol.indexOf(r.curKey.split("/")[0]) : -1;
  sel.value = (mine >= 0 && fs.includes(mine)) ? String(mine) : String(fs.length > 1 ? -1 : fs[0]);
  sel.hidden = fs.length <= 1;
  grid();
  $("modal").hidden = false;
  $("mg").scrollTop = 0;
}
function grid(){
  const g = $("mg"); g.textContent = "";
  const v = parseInt($("mf").value, 10);
  const fs = v >= 0 ? [v] : D.chap[cur.c];
  const p = picks[cur.n[0]];
  for (const fi of fs){
    if (fs.length > 1) g.appendChild(el("div","fh",D.fol[fi]));
    for (const fn of D.files[fi]){
      const k = D.fol[fi] + "/" + fn;
      const t = el("div","th");
      if (k === cur.curKey) t.classList.add("cur");
      if (k === p) t.classList.add("sel");
      t.appendChild(fig(src(k), k === cur.curKey ? "いま" : (fn.replace(/\\.[^.]+$/,"") === "1" ? "公式画像" : null)));
      t.appendChild(el("div","fn",fn));
      t.title = k;
      t.onclick = () => {
        for (const n of cur.n) { if (k === cur.curKey) delete picks[n]; else picks[n] = k; }
        keep(); close(); render();
        const b = $("r" + cur.n[0]); if (b) b.scrollIntoView({block:"center"});
      };
      g.appendChild(t);
    }
  }
}
function close(){ $("modal").hidden = true; }
$("mf").onchange = grid;
$("mclose").onclick = close;
$("modal").onclick = (e) => { if (e.target.id === "modal") close(); };
document.addEventListener("keydown", (e) => { if (e.key === "Escape") close(); });
$("only").onchange = render;
$("clear").onclick = () => { if (confirm("選んだ絵を全部取り消しますか？")) { picks = {}; keep(); render(); } };
$("save").onclick = () => {
  const by = {}; for (const r of D.rows) for (const n of r.n) by[n] = r;
  const ns = Object.keys(picks).map(Number).sort((a,b)=>a-b);
  const lines = [
    "# 入れ替え表で選んだ絵（" + D.title + "／表を作った時刻 " + D.made + "）",
    "#@title\\t" + D.title,
    "# 番号<タブ>絵<タブ>字幕の文。絵が「-」の行は「手で選んだ絵を外して、機械に任せる」",
    "# このファイルは はじめる.bat → 2 のときに 差し替え.txt へ自動で取り込まれます",
  ];
  for (const n of ns){ const r = by[n]; if (!r) continue; lines.push(n + "\\t" + picks[n] + "\\t" + (r.txs[r.n.indexOf(n)] || "")); }
  const blob = new Blob(["﻿" + lines.join("\\r\\n") + "\\r\\n"], {type:"text/plain"});
  const a = document.createElement("a"); a.href = URL.createObjectURL(blob);
  // ファイル名は**英数字だけ**にする。日本語の名前は、ブラウザや環境によって
  // 「download」に置きかわることがある（こちらの確かめで実際にそうなった）。
  // どの動画の選び方かは、ファイルの中の #@title の行で見分ける。
  a.download = "irekae.txt"; document.body.appendChild(a); a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 3000);
  toast("保存しました（ダウンロードに「irekae.txt」）。はじめる.bat → 2 で入れ替わります");
};
render();
<@@/script>
</body></html>
"""


def irekae_basho():
    u"""入れ替え_<動画>.txt を探す所。ダウンロード・確認用・その他・作業フォルダ。"""
    out = []
    home = os.path.expanduser(u"~")
    for d in (os.path.join(home, u"Downloads"), os.path.join(home, u"ダウンロード"),
              os.path.join(os.environ.get(u"USERPROFILE", home), u"Downloads"),
              os.path.join(HERE, KAKUNIN_DIR), os.path.join(HERE, SONOTA_DIR), HERE):
        if d not in out and os.path.isdir(d):
            out.append(d)
    return out


def irekae_dare(path):
    u"""入れ替えファイルの #@title の行（どの動画の選び方か）。無ければ None。"""
    try:
        for line in io.open(path, encoding="utf-8-sig", errors="replace"):
            if line.startswith(u"#@title\t"):
                return line.split(u"\t", 1)[1].strip()
    except Exception:
        pass
    return None


def irekae_gyou(path):
    u"""入れ替えファイルの行を読む。[(番号, 絵 または "-", 字幕の文)]"""
    out = []
    for line in io.open(path, encoding="utf-8-sig", errors="replace").read() \
            .replace("\r\n", "\n").split("\n"):
        if not line.strip() or line.lstrip().startswith(u"#"):
            continue
        c = [x.strip() for x in line.split(u"\t")]
        if len(c) < 2 or not c[0].isdigit() or not c[1]:
            continue
        out.append((int(c[0]), c[1], c[2] if len(c) >= 3 else u""))
    return out


def irekae_maji(gyou_atarashii, path_sashi, hizuke=u""):
    u"""差し替え.txt に取り込む。返すのは (入れた数, 外した数)。

    同じ所を指している行は**新しいほうだけ残す**：
      ・字幕の文（3列目）が同じ行
      ・文の無い行は、番号が同じ行
    絵が「-」の行は「手で選んだ絵を外す」＝消すだけで、足さない。
    """
    aru = []
    if os.path.exists(path_sashi):
        aru = io.open(path_sashi, encoding="utf-8-sig", errors="replace").read() \
            .replace("\r\n", "\n").split("\n")
    bun = set(tx for (_n, _e, tx) in gyou_atarashii if tx)
    ban = set(n for (n, _e, _tx) in gyou_atarashii)
    nokosu = []
    for line in aru:
        t = line.strip()
        if not t or t.startswith(u"#"):
            nokosu.append(line)
            continue
        c = [x.strip() for x in t.split(u"\t")] if u"\t" in t \
            else re.split(r"[\u3000 ]+", t, maxsplit=1)
        no = int(c[0]) if c and c[0].isdigit() else None
        tx = c[2] if (u"\t" in t and len(c) >= 3) else u""
        if (tx and tx in bun) or (not tx and no is not None and no in ban):
            continue
        nokosu.append(line)
    while nokosu and not nokosu[-1].strip():
        nokosu.pop()
    ireta = [g for g in gyou_atarashii if g[1] != u"-"]
    if ireta:
        nokosu.append(u"")
        nokosu.append(u"# 入れ替え表から（%s）" % hizuke)
        for (n, e, tx) in ireta:
            nokosu.append(u"%d\t%s\t%s" % (n, e, tx) if tx else u"%d\t%s" % (n, e))
    io.open(path_sashi, "w", encoding="utf-8", newline="\r\n").write(
        u"\n".join(nokosu) + u"\n")
    return len(ireta), len(gyou_atarashii) - len(ireta)


def irekae_torikomu():
    u"""ダウンロードにある入れ替え表の保存（irekae.txt）を、差し替え.txt に取り込む。

    ■ 名前は英数字（irekae.txt）。どの動画のものかは**中の #@title** で見分ける
      日本語の名前（入れ替え_○○.txt）は、ブラウザや環境によって「download」に
      置きかわることがあった（こちらの確かめで実際にそうなった）。
      ブラウザは同じ名前だと「irekae (1).txt」にするので、頭の名前で探す。

    一度取り込んだファイルは その他/_取り込んだ入れ替え.txt に控え、二度は入れない
    （あとで本人が 差し替え.txt を手で直したのを、古い選び方で上書きしないため）。

    ■ スマホで決めた絵（2026-11-20・本人の指定）
      掲示板の「修正を決定」で決めた絵は、制作パックの 99_確認不要/その他/irekae_sumaho.txt に入って届く
      （メニューの Prepare が作業フォルダの その他 へ写す）。パックを落とし直すたびに、同じ中身のファイルが
      新しい日時で届くので、**中身（md5）が同じものも二度は入れない**（入れると、そのあと入れ替え表で
      選び直した所を古い決定で上書きする）。
    """
    na = DOUGA_NA
    atama = u"入れ替え_" + na
    kiroku = os.path.join(HERE, SONOTA_DIR, IREKAE_KIROKU)
    mita = set()
    if os.path.exists(kiroku):
        for line in io.open(kiroku, encoding="utf-8-sig", errors="replace"):
            if line.strip() and not line.startswith(u"#"):
                mita.add(line.rstrip(u"\r\n"))
    kouho = []
    for d in irekae_basho():
        try:
            names = os.listdir(d)
        except Exception:
            continue
        for f in names:
            if not f.lower().endswith(u".txt"):
                continue
            p = os.path.join(d, f)
            if f.lower().startswith(u"irekae"):
                if irekae_dare(p) != na:
                    continue        # 別の動画の選び方
            elif f.startswith(atama):
                nokori = f[len(atama):-4].strip()
                if nokori and not re.match(r"^\(\d+\)$", nokori):
                    continue        # 別の動画（名前の頭が同じだけ）
                dare = irekae_dare(p)
                if dare is not None and dare != na:
                    continue
            else:
                continue
            sirushi = u"%s\t%d\t%d" % (os.path.abspath(p), int(os.path.getmtime(p)),
                                        os.path.getsize(p))
            # 前の控え（場所・日時・大きさの3つ）に当たれば取り込み済み。これからの控えは中身（md5）で書く
            # （同じ秒に同じ大きさで決め直すと、3つでは別の中身を「取り込み済み」と見なしていた）
            if sirushi in mita:
                continue
            try:
                nakami = u"md5\t" + hashlib.md5(io.open(p, "rb").read()).hexdigest()
            except Exception:
                nakami = u""
            if nakami and nakami in mita:
                continue            # 中身が同じものは取り込み済み（パックを落とし直しても二度は入れない）
            kouho.append((os.path.getmtime(p), p, sirushi, nakami))
    if not kouho:
        return 0
    if not os.path.isdir(os.path.join(HERE, SONOTA_DIR)):
        os.makedirs(os.path.join(HERE, SONOTA_DIR))
    sashi = os.path.join(HERE, SASHIKAE)
    if os.path.exists(sashi):
        shutil.copy2(sashi, os.path.join(HERE, SONOTA_DIR, u"_差し替え_取り込む前.txt"))
    zen = 0
    for (mt, p, sirushi, nakami) in sorted(kouho):
        g = irekae_gyou(p)
        ireta, hazushi = irekae_maji(
            g, sashi, time.strftime(u"%Y-%m-%d %H:%M", time.localtime(mt)))
        dare = u"スマホで決めた絵" if os.path.basename(p).lower().startswith(u"irekae_sumaho") \
            else u"入れ替え表の選び方"
        say(u"%sを 差し替え.txt に取り込みました: %d か所%s（%s）"
            % (dare, ireta, (u"・機械に任せる %d か所" % hazushi) if hazushi else u"", p))
        zen += ireta + hazushi
        with io.open(kiroku, "a", encoding="utf-8") as f:
            if nakami:
                f.write(nakami + u"\n")
                f.write(u"# " + sirushi + u"\n")      # 人が読むため（見分けには使わない）
            else:
                f.write(sirushi + u"\n")
    return zen


def irekae_hyou(rows, starts, ends, chaps, images, imgpath, cache, root,
                daiji=None, fol=KAKUNIN_DIR):
    u"""確認用/入れ替え表.html を書く。ブラウザで開いて、押すだけで絵を選び直せる。

    番号は 確認用/一覧.txt と同じ（章カードも1コマ）。差し替え.txt の番号と同じ数え方。
    候補は**その字幕の章の作品フォルダ**の絵だけ（別の作品は並べない）。
    作品の頭の1文（題字の画面）は1行にまとめ、選ぶと文ぜんぶの絵が替わる。
    """
    import json
    try:
        from pathlib import Path
    except Exception:
        return None

    def uri(p):
        try:
            return Path(os.path.abspath(p)).as_uri()
        except Exception:
            return u""

    if not os.path.isdir(fol):
        os.makedirs(fol)
    fols = []
    files = {}
    for k in images:
        if u"/" not in k:
            continue
        f = k.split(u"/", 1)[0]
        if f == MUJI.split(u"/")[0]:
            continue
        if f not in files:
            files[f] = []
            fols.append(f)
        files[f].append(k.split(u"/", 1)[1])
    fols.sort(key=natkey)
    fidx = dict((f, i) for i, f in enumerate(fols))

    def tsukau(names):
        out = []
        for w in names:
            w = w.strip()
            if not w:
                continue
            hit = [f for f in fols if f == w] or [f for f in fols if w in f]
            for f in hit:
                if fidx[f] not in out:
                    out.append(fidx[f])
        return out

    daihon = shou_no_wasuu(rows, chaps) if chaps else [u""] * len(rows)
    zenbu = tsukau([e for (_k, _t, eps) in (chaps or []) for e in eps]) \
        or list(range(len(fols)))
    chap, ckey = [], {}

    def chap_no(s):
        fs = tsukau(s.split(u" / ")) if s else []
        if not fs:
            fs = zenbu
        k = u",".join(str(x) for x in fs)
        if k not in ckey:
            ckey[k] = len(chap)
            chap.append(fs)
        return ckey[k]

    te = set()
    tp = os.path.join(HERE, TSUKATTA)
    if os.path.exists(tp):
        for line in io.open(tp, encoding="utf-8-sig", errors="replace"):
            t = line.strip()
            if t.isdigit():
                te.add(int(t))
    dj = {}
    for (s0, e0, _t, _a, _b) in (daiji or []):
        for j in range(s0, e0 + 1):
            dj[j] = s0
    out_rows = []
    i = 0
    while i < len(rows):
        _du, img, tx = rows[i]
        if i in dj:
            s0 = dj[i]
            mem = [j for j in range(i, len(rows)) if dj.get(j) == s0]
            kind = u"daiji"
        else:
            mem = [i]
            kind = u"card" if img.startswith(u"@@card") else \
                (u"muji" if img == MUJI else u"e")
        p = imgpath.get(img) or cache.get(img) or u""
        out_rows.append({
            u"n": [j + 1 for j in mem],
            u"t": mmss(starts[i]),
            # 本編での始まり（秒）。スマホで再生している字幕を追いかけるのに使う（t は1秒刻みの表示用）
            u"s": round(starts[i], 2),
            u"tx": u"".join((rows[j][2] or u"").strip() for j in mem),
            u"txs": [(rows[j][2] or u"").strip() for j in mem],
            u"cur": uri(p) if p and os.path.exists(p) else u"",
            u"curKey": img if (u"/" in img and not img.startswith(u"@@")
                               and img != MUJI) else u"",
            u"kind": kind,
            u"te": any((j + 1) in te for j in mem),
            u"c": chap_no(daihon[i]) if kind != u"muji" else -1,
        })
        i = mem[-1] + 1
    # 無地の章は候補なし（その作品のフォルダが無い）
    chap.append([])
    for r in out_rows:
        if r[u"c"] == -1:
            r[u"c"] = len(chap) - 1
    D = {u"title": DOUGA_NA,
         u"made": time.strftime(u"%Y-%m-%d %H:%M"),
         u"root": uri(root).rstrip(u"/"),
         u"fol": fols,
         u"files": [sorted(files[f], key=natkey) for f in fols],
         u"chap": chap,
         u"rows": out_rows}
    js = json.dumps(D, ensure_ascii=False).replace(u"</", u"<\\/")
    # ■ テンプレートの中の閉じタグは「<@@/script>」と書いてある（2026-11-15）
    #   この .py は掲示板の <script type="text/plain"> に貼られて本人に届く。
    #   本物の閉じタグを書くと、そこで掲示板のブロックが切れてしまう
    #   （sync_py.py が「閉じタグが入っています」で止めた）。書き出すときに戻す。
    #   差し込む所の印も英大文字にしない（英大文字の印は build.py が
    #   「埋められなかった印」と見て止める）。
    html = IREKAE_TEMPLATE.replace(u"<@@/script>", u"<" + u"/script>") \
        .replace(u"@@題@@", D[u"title"].replace(u"<", u"＜")) \
        .replace(u"@@データ@@", js)
    out = os.path.join(fol, IREKAE_HTML)
    io.open(out, "w", encoding="utf-8", newline="\n").write(html)
    IREKAE_D[0] = D             # スマホ用（sumaho_tsukuru）が同じ材料を使う
    say(u"%s/入れ替え表.html を書きました（字幕 %d か所・候補の作品 %d）。"
        u"ブラウザで開くと、押すだけで絵を選び直せます" % (KAKUNIN_NA, len(out_rows), len(fols)))
    say(u"  保存したら はじめる.bat → 2 で入れ替わります（ダウンロードから自動で読み込みます）")
    return out


# ------------------------------------------------ スマホ用（本人の指定・2026-11-19）
#
# > スマホからでも画像の変更依頼ができるように、制作ボード側から、説明に登場する作品の
# > 画像一覧と、生成した動画が見えるようにしたいです。
#
# 絵と動画は本人のパソコンの中にしか無い。ボード（おすすめ側）はパソコンで開いたときに
# 「スマホ用を上げる」でこのフォルダを受け取り、ボードの置き場（assets）に預ける。スマホでは
# 章ごとの動画を見て、字幕ごとに絵を選ぶ（ボードの db に控える）。パソコンでボードを開いて
# 「irekae.txt を保存」→ メニューの 2 が今までどおり 差し替え.txt に取り込む（入れ替え表と同じ形）。
#
#   確認用/スマホ用/一覧.json   … 入れ替え表と同じ材料（字幕・章・作品の絵の名前）＋絵の位置＋動画
#                  e_000.jpg …   … 作品ごとの小さい絵（240×135）を1枚の紙にまとめたもの。
#                                   ボードの置き場は**ファイルの数**に上限があるので、1枚ずつにしない
#                  u_000.jpg …   … この動画で**いま使っている絵**だけの紙（字幕の一覧はこれだけ読む。
#                                   作品の紙を20作品ぶん同時に開くと、スマホが落ちる大きさになる）
#                  d_000.mp4 …   … 章（右上の作品の区切り）ごとの 360p の軽い動画（1つ 20MiB 未満）
#
# 小さい絵は その他/_スマホ用の小さい絵/ に控え、2回目からは元の大きい絵を読み直さない。
IREKAE_D = [None]
SUMAHO_DIR = u"スマホ用"
SUMAHO_CELL = (240, 135)
SUMAHO_COLS = 10
SUMAHO_MAI = 100            # 1枚の紙に入れる数（10×10＝2400×1350。スマホが一度に開ける大きさに抑える）
SUMAHO_JOUGEN = 19 * 1024 * 1024


def sumaho_tsukuru(D, imgpath, final, op_byou, spans):
    u"""確認用/スマホ用/ を作る。戻り値 (絵の数, 紙の数, 動画の数, 合計の大きさ) か None。"""
    import json
    try:
        from PIL import Image
    except Exception:
        say(u"スマホ用: Pillow が無いので作れません（pip install pillow）")
        return None
    out = os.path.join(HERE, KAKUNIN_DIR, SUMAHO_DIR)
    if os.path.isdir(out):
        shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    kd = os.path.join(HERE, SONOTA_DIR, u"_スマホ用の小さい絵")
    if not os.path.isdir(kd):
        os.makedirs(kd)
    cw, ch = SUMAHO_CELL

    def chiisai(k):
        p = imgpath.get(k)
        if not p or not os.path.exists(p):
            return None
        st = os.stat(p)
        h = hashlib.md5((u"%s|%d|%d|%dx%d" % (p, st.st_size, int(st.st_mtime), cw, ch))
                        .encode("utf-8")).hexdigest()[:20]
        c = os.path.join(kd, h + u".jpg")
        if os.path.exists(c):
            try:
                return Image.open(c).convert("RGB")
            except Exception:
                pass
        try:
            im = Image.open(p)
            try:
                im.draft("RGB", (cw * 2, ch * 2))
            except Exception:
                pass
            im = im.convert("RGB")
            im.thumbnail((cw, ch))
            th = Image.new("RGB", (cw, ch), (17, 17, 17))
            th.paste(im, ((cw - im.size[0]) // 2, (ch - im.size[1]) // 2))
            th.save(c, quality=80)
            return th
        except Exception:
            return None

    # 候補になる作品だけ（章が指している作品フォルダ）
    kouho_f = sorted(set(fi for c in D[u"chap"] for fi in c))
    atarashii = dict((fi, j) for j, fi in enumerate(kouho_f))
    fol = [D[u"fol"][fi] for fi in kouho_f]
    files = [D[u"files"][fi] for fi in kouho_f]
    chap = [[atarashii[fi] for fi in c if fi in atarashii] for c in D[u"chap"]]
    def kami_ni(keys, atama, sheets, pos):
        u"""keys を SUMAHO_MAI 枚ずつの紙にして、sheets と pos（絵 → [紙, 何番目]）に足す。"""
        n = 0
        for s0 in range(0, len(keys), SUMAHO_MAI):
            kumi = keys[s0:s0 + SUMAHO_MAI]
            gyou = (len(kumi) + SUMAHO_COLS - 1) // SUMAHO_COLS
            kami = Image.new("RGB", (cw * SUMAHO_COLS, ch * gyou), (17, 17, 17))
            for i, k in enumerate(kumi):
                th = chiisai(k)
                if th is not None:
                    kami.paste(th, ((i % SUMAHO_COLS) * cw, (i // SUMAHO_COLS) * ch))
                    n += 1
                pos[k] = [len(sheets), i]
            fn = u"%s_%03d.jpg" % (atama, len(sheets))
            kami.save(os.path.join(out, fn), quality=72, optimize=True)
            sheets.append({u"file": fn, u"n": len(kumi), u"rows": gyou})
        return n

    sheets, pos, kazu = [], {}, 0
    for j, f in enumerate(fol):
        kazu += kami_ni([f + u"/" + n for n in files[j]], u"e", sheets, pos)
        if (j + 1) % 5 == 0:
            say(u"  スマホ用の小さい絵: %d / %d 作品" % (j + 1, len(fol)))
    # いま使っている絵だけの紙
    tsukatte = []
    for r in D[u"rows"]:
        k = r.get(u"curKey") or u""
        if k and k not in tsukatte:
            tsukatte.append(k)
    u_sheets, u_pos = [], {}
    kami_ni(tsukatte, u"u", u_sheets, u_pos)

    # 章ごとの軽い動画（オープニングは最初の章に入る）
    clips = []
    if final and os.path.exists(final) and spans:
        zen = douga_nagasa(final)
        shigoto = []
        for i, (st, en, ti) in enumerate(spans):
            a0 = 0.0 if i == 0 else st + op_byou
            b0 = zen if i == len(spans) - 1 else en + op_byou
            if b0 - a0 < 0.3:
                continue
            shigoto.append((len(shigoto), a0, b0, ti))

        def kiri(job):
            k, a0, b0, ti = job
            dst = os.path.join(out, u"_d_%03d.mp4" % k)
            for crf in (30, 35):
                r = subprocess.run([need("ffmpeg"), "-y", "-loglevel", "error", "-ss", "%.3f" % a0,
                                    "-i", final, "-t", "%.3f" % (b0 - a0),
                                    "-vf", "scale=-2:360,fps=24", "-c:v", "libx264", "-preset", "veryfast",
                                    "-crf", str(crf), "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "64k",
                                    "-ac", "1", "-movflags", "+faststart", dst],
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                if r.returncode == 0 and os.path.exists(dst) and os.path.getsize(dst) <= SUMAHO_JOUGEN:
                    return dst
            if os.path.exists(dst):
                os.remove(dst)
            return None
        # 章ごとに独立した仕事なので、並べて作る（2026-11-20・本人「時間がかかりすぎる」）。1本ごとの作り方は前と同じ
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=max(1, min(4, os.cpu_count() or 2))) as ex:
            dekita = list(ex.map(kiri, shigoto))
        for (k, a0, b0, ti), dst in zip(shigoto, dekita):
            if not dst:
                say(u"  ⚠ スマホ用の章の動画（%s）が作れないか大きすぎました（とばします）"
                    % ((ti or u"").split(u"\\N")[0] or u"はじめに"))
                continue
            fn = u"d_%03d.mp4" % len(clips)
            os.replace(dst, os.path.join(out, fn))
            na = u"はじめに" if ti == MUDAI else (ti or u"").split(u"\\N")[0]
            clips.append({u"file": fn, u"title": na, u"st": round(a0, 2), u"en": round(b0, 2)})

    # 選び直しを学ぶ（2026-11-21）: 字幕ごとに出てくる人（hito）と、覚えた絵の人（manabi）。
    # 掲示板が、候補をその字幕の人を覚えた絵から先に並べ、「覚えた: 名前」の印を付けるのに使う
    def _fol1(r):
        c = r.get(u"c", -1)
        cs = D[u"chap"][c] if (isinstance(c, int) and 0 <= c < len(D[u"chap"])) else []
        return D[u"fol"][cs[0]] if len(cs) == 1 else None
    _buf = {}
    for r in D[u"rows"]:
        if _fol1(r):
            _buf.setdefault(_fol1(r), []).extend(r.get(u"txs") or [r.get(u"tx") or u""])
    _paras, _pf = [], []
    for _f, _t in _buf.items():
        for _b in re.split(u"(?<=。)", u"".join(_t)):
            if _b.strip():
                _paras.append(_b.strip())
                _pf.append(_f)
    _ji = hito_jisho(_paras, _pf)
    _utsuru = manabi_shiru(MANABI[0], _ji)[0] if MANABI[0] else {}
    rows = []
    for r in D[u"rows"]:
        rr = dict((k, v) for k, v in r.items() if k != u"cur")
        _f = _fol1(r)
        rr[u"hito"] = sorted(hito_no_ji(r.get(u"tx") or u"", _ji.get(_f, {}))) if _f else []
        rows.append(rr)
    J = {u"v": 1, u"title": D[u"title"], u"made": D[u"made"], u"op": round(op_byou, 2),
         u"manabi": dict((k, sorted(v)) for k, v in _utsuru.items() if k in pos),
         u"fol": fol, u"files": files, u"chap": chap, u"rows": rows,
         u"sheets": sheets, u"cell": [cw, ch], u"cols": SUMAHO_COLS, u"pos": pos,
         u"u_sheets": u_sheets, u"u_pos": u_pos,
         u"kou": sorted(k for k in pos if wa_koushiki(k)), u"clips": clips}
    io.open(os.path.join(out, u"ichiran.json"), "w", encoding="utf-8").write(
        json.dumps(J, ensure_ascii=False))
    ookisa = sum(os.path.getsize(os.path.join(out, f)) for f in os.listdir(out))
    return kazu, len(sheets) + len(u_sheets), len(clips), ookisa


def load_sashikae(path, images, moji=None):
    u"""差し替え.txt を読む。{番号(1から): 画像のファイル名}

    ■ 3列目に「字幕の文」を書ける（2026-10-12・本人の指摘）

    > 元々私が指定した時とは字幕一つ一つの長さが変わっているため、
    > 私の指定した内容と字幕がリンクしていない部分があります

    そのとおりで、**番号は動く。** 字幕の切り方を変えると
    （台本を直しても、こちらがコードを直しても）全部の番号がずれ、
    26件の指定が1つずつ隣の字幕に当たっていた。

        v154  15番=章カード  16番「まずヒトガミの目的。」→3-14-157
        v155  14番=章カード  15番「まずヒトガミの目的。」→3-14-156  ← ずれた

    番号は「動く目印」なので、留めるなら**字幕の文**。
    3列目に文を書いておけば、切り方が変わってもそこへ付いていく。

        16	3-14-157	まずヒトガミの目的。

    3列目が無い行は、これまでどおり番号で当てる（当たった文は必ず出す）。
    """
    if not os.path.exists(path):
        return {}
    out, machigai = {}, []
    if moji is None:
        moji = {}
    kouho = load_kouho(os.path.join(HERE, KOUHO_FILE))
    for line in io.open(path, encoding="utf-8-sig", errors="replace").read() \
            .replace("\r\n", "\n").split("\n"):
        t = line.strip()
        if not t or t.startswith(u"#"):
            continue
        # ■ タブで区切った行は、**2列目をまるごと**絵の名前として読む（2026-11-15）
        #
        #   入れ替え表が書く行は「番号<タブ>フォルダ/ファイル<タブ>字幕の文」。
        #   おすすめ紹介のフォルダ名には空白が入る（「コードギアス 反逆のルルーシュ」）。
        #   下の読み方は空白でも切るので、2列目が「コードギアス」になり、
        #   **その名前を含む絵の1枚目**に当たっていた。
        #   2列目がそのまま絵の名前になっているときだけ、こちらで読む
        #   （それ以外は今までどおり。手で書いた行の読み方は変えない）。
        if u"\t" in t:
            c2 = [x.strip() for x in t.split(u"\t")]
            c2 = [x for x in c2 if x and x not in (u"タブ", u"TAB", u"tab", u"\\t")]
            if len(c2) >= 2 and c2[0].isdigit() and c2[1] in images:
                out[int(c2[0])] = c2[1]
                if len(c2) >= 3:
                    moji[int(c2[0])] = u" ".join(c2[2:]).strip()
                continue
        # 表計算から貼ると、タブの列に「タブ」という字がそのまま入ることがある。
        # 実際に9番と18番がそれで当たらなかったので、落としてから読む。
        c = [x for x in re.split(r"[\t\uFF09\u3000 ]{1,}", t)
             if x and x.strip() not in (u"タブ", u"TAB", u"tab", u"\\t")]
        if len(c) < 2:
            if len(c) == 1 and c[0].strip().isdigit():
                continue          # 番号だけの行（本人が空けた所）は黙ってとばす
            continue
        try:
            no = int(c[0].strip())
        except ValueError:
            continue
        shirushi = u" ".join(c[1:]).strip()
        # 2列目だけで絵が決まるなら、3列目以降は**字幕の文**として読む。
        # （ファイル名に空白が入ることがあるので、決まらなければ元の読み方）
        if len(c) >= 3:
            tango = c[1].strip()
            # ■ 行末までで絵が決まるなら、そちらが本物（2026-10-14）
            #
            #   おまかせ.txt は 直す.py が
            #   「番号 <タブ> フォルダ/ファイル名」で書く。
            #   フォルダ名には**空白が入る**（「無職転生Ⅲ 第12話」）。
            #   空白でも切って3列目を字幕の文として読むと、
            #   2列目が「無職転生Ⅲ」になってしまう。
            #   それは**どの絵の道にも入っている**ので、
            #   当たりの1枚目（第11話の1枚目）が
            #   **104か所ぜんぶに**当たっていた（おまかせが丸ごと死ぬ）。
            #
            #   3列目に字幕の文を書くときの2列目は「3」や「3-14-157」で、
            #   行末まで continue で読んでも絵にはならない。
            #   だから「行末までで決まるか」を先に見れば、両方が立つ。
            zen = code_to_img(shirushi, images) \
                or [x for x in images if shirushi in x]
            if not zen and (re.match(r"^[1-9]$", tango)
                            or code_to_img(tango, images)
                            or any(tango in k for k in images)):
                shirushi = tango
                moji[no] = u" ".join(c[2:]).strip()
        # ① 「3」のような1桁は、直す.py が出した紙の候補の番号
        if re.match(r"^[1-9]$", shirushi):
            kimari = kouho.get((no, int(shirushi)))
            if kimari:
                out[no] = kimari
                continue
            machigai.append(u"%d番の候補 %s がありません"
                            u"（先に「はじめる.bat」→ N で紙を作ってください）"
                            % (no, shirushi))
            continue
        # ② 短い番号(3-11-056)を試し、だめならファイル名の一部として探す
        kimari = code_to_img(shirushi, images)
        if not kimari:
            atari = [k for k in images if shirushi in k]
            kimari = sorted(atari)[0] if atari else None
        if not kimari:
            tasuke = u""
            if code_norm(shirushi):
                # ■ **使える番号の幅まで出す**（2026-10-22・本人の 3-11-131）
                #
                # 「その番号の絵がありません」だけでは、いくつに直せば
                # よいのかが分からない。第11話は 69枚しか無いので
                # 3-11-131 は端から存在しない。**使える幅を言えば、
                # その場で直せる。**
                # ■ code_norm は**文字列ではなく (期,話,通し番号) の組**を返す。
                #   ここを文字列として split して、本人のパソコンで落とした
                #   （2026-10-22・v166。動画が1本も作れなくなった）。
                #   **本人の所でしか通らない枝を、検査が通っていなかった。**
                nn = code_norm(shirushi)
                aru = []
                for k in images:
                    c2 = code_norm(img_code(k))
                    if c2 and c2[0] == nn[0] and c2[1] == nn[1]:
                        aru.append(c2[2])
                if aru:
                    tasuke = (u"（その話数にあるのは %d-%02d-%03d 〜 %d-%02d-%03d の"
                              u" %d枚です）"
                              % (nn[0], nn[1], min(aru),
                                 nn[0], nn[1], max(aru), len(aru)))
                else:
                    tasuke = u"（その番号の絵が画像フォルダにありません）"
            machigai.append(u"%d番の「%s」に当たる絵がありません%s"
                            % (no, shirushi, tasuke))
            continue
        out[no] = kimari
    for m in machigai:
        say(u"  差し替え: " + m)
    return out


def normalize(src, dst, w, h, fit):
    if fit == "cover":
        vf = ("scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d" % (w, h, w, h))
    elif fit == "contain":
        vf = ("scale=%d:%d:force_original_aspect_ratio=decrease,"
              "pad=%d:%d:(ow-iw)/2:(oh-ih)/2:color=black" % (w, h, w, h))
    else:  # blur
        vf = ("[0:v]scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d,"
              "boxblur=26:2,eq=brightness=-0.09[bg];"
              "[0:v]scale=%d:%d:force_original_aspect_ratio=decrease[fg];"
              "[bg][fg]overlay=(W-w)/2:(H-h)/2" % (w, h, w, h, w, h))
    cmd = [need("ffmpeg"), "-y", "-loglevel", "error", "-i", src]
    cmd += (["-filter_complex", vf] if fit == "blur" else ["-vf", vf])
    cmd += ["-frames:v", "1", dst]
    run(cmd)


def e_no(img):
    u"""絵のファイル名から「アニメ何話の絵か」を取り出す。

    絵は 話数フォルダ/ファイル名 で置かれているので、
    フォルダ名がそのまま話数です。別に書き足す必要はありません
    （二重に持つと必ず食いちがうので、持たせません）。
    """
    if not img or img.startswith(u"@@"):
        return u""
    return img.split(u"/")[0] if u"/" in img else u""


# ------------------------------------------------ 絵の短い番号（期-話-通し番号）
#
# 本人の指定（2026-10-04）:
#   「それぞれのフォルダ内に、画像とその番号がわかる一覧表を作成し、
#     それぞれどの画像を割り当てるのか正確にかつ簡単に指示できるようにしたい」
#
# 「無職転生Ⅲ 第11話/056_pTrupzRmdVSYPWm_x2.png」は打つのがつらい。
# フォルダ名と、ファイル名の頭についている番号だけで一意に決まるので、
#   期 - 話 - 通し番号      →  3-11-056
# と書けるようにする。どこでもこの書き方が通るようにそろえる。
KI_KIGOU = ((u"Ⅲ", 3), (u"Ⅱ", 2), (u"III", 3), (u"II", 2))


def fol_code(fol):
    u"""話数フォルダ名 → (期, 話)。分からなければ None。"""
    if not fol:
        return None
    ki = 1
    for kigou, n in KI_KIGOU:
        if kigou in fol:
            ki = n
            break
    m = re.search(r"第\s*(\d+)\s*話", fol)
    if not m:
        return None
    return (ki, int(m.group(1)))


def img_code(img):
    u"""絵の名前 → 短い番号。例 無職転生Ⅲ 第11話/056_xxx.png → 3-11-056"""
    if not img or img.startswith(u"@@") or u"/" not in img:
        return u""
    fol, name = img.split(u"/", 1)
    ke = fol_code(fol)
    m = re.match(r"(\d+)", os.path.basename(name))
    if not ke or not m:
        return u""
    return u"%d-%02d-%03d" % (ke[0], ke[1], int(m.group(1)))


def code_norm(t):
    u"""打ちまちがいを吸収して (期, 話, 通し番号) にする。

    通るもの:  3-11-56 / 3_11_056 / Ⅲ-11-056 / Ⅲ11-056 / 3 11 56
    """
    if not t:
        return None
    u = t.strip()
    for kigou, n in KI_KIGOU:
        if u.startswith(kigou):
            u = u"%d%s" % (n, u[len(kigou):])
            break
    kazu = re.findall(r"\d+", u)
    if len(kazu) == 3:
        ki, wa, no = (int(x) for x in kazu)
    elif len(kazu) == 2 and u[:1].isdigit() and len(kazu[0]) >= 3:
        # 「311-056」のように期と話がくっついている書き方
        ki, wa, no = int(kazu[0][0]), int(kazu[0][1:]), int(kazu[1])
    else:
        return None
    if ki not in (1, 2, 3) or wa > 99:
        return None
    return (ki, wa, no)


def code_to_img(t, images):
    u"""短い番号 → 実際の絵の名前。見つからなければ None。"""
    ke = code_norm(t)
    if not ke:
        return None
    hoshii = u"%d-%02d-%03d" % ke
    atari = [k for k in images if img_code(k) == hoshii]
    return sorted(atari)[0] if atari else None


# ---------------------------------------------- 公式画像（作品フォルダの「1」）
#
# 本人の指定（2026-11-10）:
#   「C:\Youtube動画\おすすめアニメ\画像 画像はこちらのフォルダに、
#     アニメ作品ごとに保存しており、公式画像は「1」という名前で
#     保存しております。」
#
# 20選の台本は、作品の頭で「最初にご紹介する作品は、ニセコイ、
# 制作はシャフト。」と言う。本人の指定では**ここだけは公式画像**で、
# そのあとは普段どおりの字幕に戻る。
#
# ファイル名が「1」であることしか決まっていないので、拡張子は見ません
# （1.jpg / 1.png / 1.webp のどれでも拾います）。
# 番号（3-05-035）では指せません ── あちらは「期-話-通し番号」なので、
# 第N話という形の話数フォルダしか読めない（code_norm が 1〜3期に限る）。
KOUSHIKI = u"#公式"


def _e_namae(img):
    u"""絵の名前からファイル名だけを取り出す（フォルダ名を落とす）。"""
    return img.rsplit(u"/", 1)[-1] if img else u""


def koushiki_e(fols, images):
    u"""#公式 → その作品フォルダに「1」という名前で置いてある絵。

    @@話数 に書いてあるフォルダを、左から順に探します。
    見つからなければ None（そのときは次の候補＝タグに任せる）。

    ■ フォルダ名は**部分一致**で当てる（2026-11-11・出した翌日に気づいた）

    @@話数 の当て方は `resolve_focus` の `w == f or w in f` ── 部分一致。
    画面表示.txt の4列目は、だからわざと短く書いてある
    （「Just Because」→ 本人のフォルダは「Just Because！」／
      「魔王の俺が奴隷エルフを嫁にしたんだが」→ うしろに続きがある）。
    ここだけ `==` で比べていたので、**名前を短く書いた作品では
    公式画像が一生引けなかった。** 絵は当たるのに公式画像だけ無い、になる。
    **同じ名前を当てる所が2か所あって、当て方が違っていた。**
    ぴったり同じ名前を先に見て、無ければ部分一致で探す。
    空の名前は何にでも含まれてしまうので、見ない。
    """
    ichi = [k for k in images
            if u"/" in k and os.path.splitext(_e_namae(k))[0] == u"1"]
    for fol in (fols or []):
        if not fol:
            continue
        atari = [k for k in ichi if k.rsplit(u"/", 1)[0] == fol]
        if not atari:
            atari = [k for k in ichi if fol in k.rsplit(u"/", 1)[0]]
        if atari:
            return sorted(atari)[0]
    return None


# ---------------------------------------------- 無地の絵（作品のフォルダが無い章）
#
# 作品フォルダの回で、その作品のフォルダが無い章に出す。
# **別の作品の絵を出すくらいなら、何も出さない**（2026-11-11・本人のログ）。
#
# 名前は「_無地/無地.png」。画像フォルダには置かない（本人の絵の中に
# 道具の作った物を混ぜない）。作業フォルダの その他/ に作り、
# 「名前 → 置き場所」の表にだけ足す。絵の一覧には入れないので、
# 札で選ばれることも、説明づけ（miru.py）に回ることもない。
MUJI = u"_無地/無地.png"


def muji_tsukuru(w, h, iro=u"141024"):
    u"""無地の絵を その他/無地.png に作って、その道を返す。作れなければ None。"""
    d = os.path.join(HERE, SONOTA_DIR)
    out = os.path.join(d, u"無地.png")
    try:
        if not os.path.isdir(d):
            os.makedirs(d)
        iro = re.sub(u"[^0-9A-Fa-f]", u"", iro or u"")[:6] or u"141024"
        run([need("ffmpeg"), "-y", "-loglevel", "error", "-f", "lavfi",
             "-i", "color=c=0x%s:s=%dx%d" % (iro, w, h), "-frames:v", "1", out])
    except Exception:
        return None
    return out if os.path.exists(out) else None


def barakeru(lst):
    u"""並びを、**どこで切っても全体にばらけている順**に入れ替える。

    作品フォルダの絵は名前順＝ほぼ話の順に並んでいる。頭から14枚使うと
    第1話の絵ばかりになるので、まんなか・4分の1・4分の3…の順に取る。
    """
    n = len(lst)
    if n < 3:
        return list(lst)
    haba = 1
    while haba < n:
        haba *= 2

    def gyaku(i):
        r, b = 0, haba // 2
        while b:
            if i & 1:
                r |= b
            i >>= 1
            b >>= 1
        return r
    return [lst[i] for i in sorted(range(n), key=gyaku)]


# 「1」と中身が同じ絵（別の名前で保存したもの）。koushiki_onaji_sagasu が入れる。
KOUSHIKI_ONAJI = set()
KOUSHIKI_PIL_NAI = [False]      # Pillow が無くて、中身（指紋）で比べられなかった
E_SHIMON = u"_絵の指紋.txt"     # その他/ に置く。絵の指紋の控え（2回目からは読み直さない）


def wa_koushiki(img):
    u"""その絵が公式画像（作品フォルダ直下の「1」・または「1」と中身が同じ絵）か。"""
    if not img or img.startswith(u"@@") or u"/" not in img:
        return False
    return os.path.splitext(_e_namae(img))[0] == u"1" or img in KOUSHIKI_ONAJI


def e_shimon(path):
    u"""絵の指紋: (横÷縦, 9×8 の明るさの差の64ビット, 8×8 の明るさ64個)。読めなければ None。"""
    from PIL import Image
    im = Image.open(path)
    try:
        im.draft("L", (96, 96))
    except Exception:
        pass
    w0, h0 = im.size
    g = im.convert("L")
    d = g.resize((9, 8)).tobytes()
    bits = 0
    for r in range(8):
        for c in range(8):
            bits = (bits << 1) | (1 if d[r * 9 + c] > d[r * 9 + c + 1] else 0)
    return (w0 / float(max(1, h0)), bits, g.resize((8, 8)).tobytes())


def koushiki_onaji_sagasu(chaps, images, imgpath):
    u"""作品フォルダの中で、「1」と**中身が同じ絵**を探して KOUSHIKI_ONAJI に入れる（2026-11-18）。

    ■ なぜ（本人の v197 の画面）
      はじめにの章に、ニセコイの公式画像（キービジュアルと題字）が出た。本人は「1」と
      保存した絵と言うが、道具の見張りは「1 は作品の頭の1文だけ」と言っていた ──
      見分けはファイル名だけなので、**同じ絵が別の名前（91d7fdcb.jpg など）でも
      入っている**と、それは「ふつうの絵」として、はじめにや本文に出る。
      名前ではなく中身で見る: 縦横の比が 4% 以内・明るさの差の並び（64ビット）が 8 か所以内・
      8×8 に縮めた明るさの差が平均 14 以内。大きさを変えて保存し直したものも当たる。

    ■ 強めた所（2026-11-19・本人の画面: はじめにの「それでは早速紹介にうつります。」にアーリャさんの公式画像）
      ・**1バイトまで同じ写し**は、Pillow が無くても確実に当てる（大きさが同じものだけ中身を比べる）
      ・作品フォルダの**中の下のフォルダ**にあっても比べる（前は同じフォルダの中だけ）
      ・Pillow が無くて中身を比べられないときは、黙らずに知らせる（KOUSHIKI_PIL_NAI）
    """
    KOUSHIKI_ONAJI.clear()
    KOUSHIKI_PIL_NAI[0] = False
    try:
        from PIL import Image  # noqa: F401
        pil = True
    except Exception:
        pil = False
        KOUSHIKI_PIL_NAI[0] = True
    folders = sorted(set(k.split(u"/")[0] for k in images if u"/" in k))
    tsukau = set()
    for (_k, t, eps) in (chaps or []):
        if eps and not u"".join(eps).startswith(u"＊"):
            tsukau.update(fol_ate(eps, folders))
    ichi = {}
    for k in images:
        if u"/" in k and os.path.splitext(_e_namae(k))[0] == u"1":
            f = k.split(u"/")[0]          # 作品フォルダ（下のフォルダの「1」も、その作品の「1」）
            if f in tsukau:
                ichi.setdefault(f, []).append(k)
    if not ichi:
        return []
    hikae_p = os.path.join(HERE, SONOTA_DIR, E_SHIMON)
    hikae = {}
    if os.path.exists(hikae_p):
        for line in io.open(hikae_p, encoding="utf-8", errors="replace"):
            c = line.rstrip(u"\r\n").split(u"\t")
            if len(c) == 4:
                try:
                    hikae[c[0]] = (float(c[1]), int(c[2], 16), bytes.fromhex(c[3]))
                except Exception:
                    pass
    atarashii = [0]

    def shimon(k):
        p = imgpath.get(k) or os.path.join(HERE, k)
        try:
            st = os.stat(p)
        except OSError:
            return None
        kagi = u"%s|%d|%d" % (p, st.st_size, int(st.st_mtime))
        if kagi in hikae:
            return hikae[kagi]
        try:
            v = e_shimon(p)
        except Exception:
            return None
        hikae[kagi] = v
        atarashii[0] += 1
        return v

    def michi(k):
        return imgpath.get(k) or os.path.join(HERE, k)

    def md5(p):
        try:
            return hashlib.md5(open(p, "rb").read()).hexdigest()
        except Exception:
            return None

    deta = []
    for f, ichis in sorted(ichi.items()):
        # ① 1バイトまで同じ写し（大きさが同じものだけ中身を比べる）
        ookisa = {}
        for k in ichis:
            try:
                ookisa.setdefault(os.path.getsize(michi(k)), []).append(md5(michi(k)))
            except OSError:
                pass
        moto = [v for v in (shimon(k) for k in ichis) if v] if pil else []
        for k in images:
            if u"/" not in k or k.split(u"/")[0] != f or k in ichis:
                continue
            try:
                sz = os.path.getsize(michi(k))
            except OSError:
                continue
            if sz in ookisa and md5(michi(k)) in ookisa[sz]:
                KOUSHIKI_ONAJI.add(k)
                deta.append(k)
                continue
            # ② 大きさを変えて保存し直したもの（指紋で比べる）
            if not moto:
                continue
            v = shimon(k)
            if not v:
                continue
            for m in moto:
                if abs(v[0] - m[0]) > 0.04 * max(v[0], m[0]):
                    continue
                if bin(v[1] ^ m[1]).count(u"1") > 8:
                    continue
                if sum(abs(x - y) for x, y in zip(bytearray(v[2]), bytearray(m[2]))) / 64.0 > 14:
                    continue
                KOUSHIKI_ONAJI.add(k)
                deta.append(k)
                break
    if atarashii[0]:
        try:
            if not os.path.isdir(os.path.join(HERE, SONOTA_DIR)):
                os.makedirs(os.path.join(HERE, SONOTA_DIR))
            io.open(hikae_p, "w", encoding="utf-8", newline=u"\n").write(u"".join(
                u"%s\t%.5f\t%016x\t%s\n" % (kk, vv[0], vv[1], vv[2].hex())
                for kk, vv in sorted(hikae.items())))
        except Exception:
            pass
    return deta


def shou_no_wasuu(rows, chaps):
    u"""各行が「台本のうえで何話の内容か」を出す。

    画面表示_○○.txt の章の行の4列目。章が変わるまで、同じ話数が続きます。
    絵の話数とこれを並べると、食いちがいがその場で見えます。
    """
    out = [u""] * len(rows)
    if not chaps:
        return out
    kiri, tsukatta = {}, set()
    hon = [r[2] for r in rows]
    for (key, _title, eps) in chaps:
        if not eps:
            continue
        for i, (_du, _img, tx) in enumerate(rows):
            if i not in tsukatta and key in tx:
                kiri[shou_atama(hon, i, _title)] = eps
                tsukatta.add(i)
                break
    ima = []
    for i in range(len(rows)):
        if i in kiri:
            ima = kiri[i]
        out[i] = u" / ".join(ima)
    return out


def hyou_gyou(i, start, du, img, tx, daihon):
    u"""一覧.txt の1行。絵の話数と、台本の話数を並べる。"""
    e = e_no(img)
    # 台本が「この話」と言っているのに、絵が別の話から来ているところに印。
    # ここが採点でいちばん効きます。
    shirushi = u""
    if e and daihon and e not in [x.strip() for x in daihon.split(u"/")]:
        shirushi = u"ちがう"
    # セリフは必ずいちばん右。印を右端に置くと、セリフの一部として
    # 読まれてしまい、採点がおかしくなります（一度そうなりかけました）。
    return u"%03d\t%s\t%.2f\t%s\t%s\t%s\t%s\t%s" % (
        i + 1, mmss(start), du, img, e, daihon, shirushi,
        tx.replace(u"\t", u" "))


ATAMA_GYOU = u"番号\t開始\t尺\t画像\t絵の話数\t台本の話数\tちがい\tセリフ"


def koma_ichiran(rows, starts, ends, cache, fol=KAKUNIN_DIR, retsu=4, gyou=5):
    u"""番号つきの「どの字幕にどの絵か」の表を、画像にして出す。

    本人の指定：
      「字幕の入った画像が表として見られ、それぞれの番号が振られており、
        番号を指定するだけで画像を入れ替える仕組みが望ましい」

    1マス = 絵 + 大きな番号 + その字幕。
    気に入らないマスの番号を 差し替え.txt に書けば、そこだけ入れ替わる。
    """
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        say(u"コマ一覧は Pillow が要ります（pip install pillow）。とばしました。")
        return 0
    FONTS = [u"C:\\Windows\\Fonts\\meiryo.ttc", u"C:\\Windows\\Fonts\\YuGothM.ttc",
             u"C:\\Windows\\Fonts\\msgothic.ttc",
             u"/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]

    def fnt(px):
        for f in FONTS:
            if os.path.exists(f):
                try:
                    return ImageFont.truetype(f, px)
                except Exception:
                    pass
        return ImageFont.load_default()

    tw, th = 420, 236
    pad, gap, shita, atama = 22, 14, 86, 64
    per = retsu * gyou
    mai = (len(rows) + per - 1) // per
    W = pad * 2 + retsu * tw + (retsu - 1) * gap
    H = atama + pad + gyou * (th + shita) + (gyou - 1) * gap + pad
    f_no, f_tx, f_hd = fnt(34), fnt(19), fnt(28)
    if not os.path.isdir(fol):
        os.makedirs(fol)
    dekita = 0
    for pg in range(mai):
        sheet = Image.new("RGB", (W, H), (14, 13, 22))
        d = ImageDraw.Draw(sheet)
        d.text((pad, 20), u"コマ一覧  %d / %d ページ   ［番号を 差し替え.txt に書くと"
               u"、その絵だけ入れ替わります］" % (pg + 1, mai), font=f_hd,
               fill=(238, 201, 115))
        for k in range(per):
            i = pg * per + k
            if i >= len(rows):
                break
            c, r = k % retsu, k // retsu
            x = pad + c * (tw + gap)
            y = atama + pad + r * (th + shita + gap)
            d.rectangle([x, y, x + tw, y + th], fill=(32, 30, 48))
            try:
                im = Image.open(cache[rows[i][1]]).convert("RGB")
                im.thumbnail((tw, th), Image.LANCZOS)
                sheet.paste(im, (x + (tw - im.width) // 2, y + (th - im.height) // 2))
            except Exception:
                d.text((x + 12, y + th // 2), u"(絵なし)", font=f_tx, fill=(150, 142, 180))
            no = u"%03d" % (i + 1)
            nw = int(d.textlength(no, font=f_no)) + 22
            d.rectangle([x, y, x + nw, y + 48], fill=(12, 10, 20))
            d.text((x + 11, y + 6), no, font=f_no, fill=(238, 201, 115))
            d.text((x + nw + 10, y + 6),
                   u"%s  %.1f秒" % (mmss(starts[i]), ends[i] - starts[i]),
                   font=f_tx, fill=(150, 142, 180))
            # いま当たっている絵の番号。入れ替えたいときは
            # 「この番号を、別の番号に」と書けばいいだけにする。
            ima = img_code(rows[i][1])
            if ima:
                d.text((x + nw + 10, y + 26), ima, font=f_tx, fill=(238, 201, 115))
            tx = rows[i][2].strip() or (u"（章タイトル）"
                                        if rows[i][1].startswith(u"@@") else u"")
            lines = wrap_ja(tx, 24, 3) if tx else []
            for n2, ln in enumerate(lines[:3]):
                d.text((x + 4, y + th + 8 + n2 * 24), ln, font=f_tx,
                       fill=(228, 222, 245))
        out = os.path.join(fol, u"コマ一覧_%02d.png" % (pg + 1))
        sheet.save(out)
        dekita += 1
    say(u"%s/コマ一覧_01.png … %dページ を作りました（%dコマ）" % (KAKUNIN_NA, dekita, len(rows)))
    say(u"  気に入らないコマの番号を その他/差し替え.txt に書けば、そこだけ入れ替わります。")
    return dekita


def write_ichiran(rows, starts, ends, fol=KAKUNIN_DIR, chaps=None):
    u"""一覧.txt だけ書く（動画は切らない）。

    採点(miru_kekka.py)が見るのはこの表だけで、短い動画は1本も見ていない。
    255本を切り出すと何分もかかるので、採点したいだけならこちらで足りる。
    """
    if not os.path.isdir(fol):
        os.makedirs(fol)
    daihon = shou_no_wasuu(rows, chaps)
    hyo = [ATAMA_GYOU]
    for i, (_du, img, tx) in enumerate(rows):
        hyo.append(hyou_gyou(i, starts[i], ends[i] - starts[i],
                             img, tx, daihon[i]))
    atama = [u"# 時刻表の作り方: " + JIKOKU[0]]
    for x in TARINAI:
        atama.append(u"# 足りない設定: " + x)
    io.open(os.path.join(fol, u"一覧.txt"), "w",
            encoding="utf-8-sig", newline="").write(
            u"\r\n".join(atama + hyo) + u"\r\n")
    say(u"%s/一覧.txt を書きました (%d行)。採点はこれだけで足ります。" % (KAKUNIN_NA, len(rows)))


def write_cuts(final, rows, starts, ends, fol=KAKUNIN_DIR, chaps=None):
    """完成した動画を、1枚ずつの短い動画に切り分ける。

    直したい場所を「7番」のように番号で指せるようにするためのもの。
    ファイル名に番号とセリフを入れてあるので、フォルダを見れば
    どれがどこか分かる。中身は完成品そのままなので、絵・字幕・音が
    本番と同じ状態で確かめられる。
    """
    ff = need("ffmpeg")
    # ■ ここでフォルダをまるごと消していた（2026-10-21・本人の指摘）
    #
    #   > 時刻の作り方は生成されず。
    #
    # ログには「確認用/時刻の作り方.txt を書きました（段落 54個）」と
    # 出ていて、嘘ではない。**書いたあと、ここで消していた。**
    # 1枚ずつの動画を作る前にフォルダを空にしていたので、
    # さきに書いた確認用の書類が毎回消えていた。
    #
    # 「落ちた」より「黙って消えた」のほうが危ない（メモリ63節）。
    # これで3回目なので、**作る物だけ消す**ようにする。
    if os.path.isdir(fol):
        for _f in os.listdir(fol):
            if _f.lower().endswith(u".mp4"):
                try:
                    os.remove(os.path.join(fol, _f))
                except Exception:
                    pass
    else:
        os.makedirs(fol)
    say(u"")
    say(u"1枚ずつの確認用動画を作っています (%d本)…" % len(rows))
    write_ichiran(rows, starts, ends, chaps=chaps)   # 表は 確認用、動画は 動画/分割版
    daihon = shou_no_wasuu(rows, chaps)
    hyo = [ATAMA_GYOU]
    for i, (_du, img, tx) in enumerate(rows):
        s0, du = starts[i], ends[i] - starts[i]
        na = re.sub(u"[\\/:*?\"<>|\r\n\t]+", u"", tx)[:24] or u"なし"
        out = os.path.join(fol, u"%03d_%s.mp4" % (i + 1, na))
        # -c copy だと近くのキーフレームまで戻ってしまい、
        # 「7番」の中身が6番から始まってしまう。番号で指せることが
        # この機能の目的なので、多少遅くても作り直して正確に切る。
        subprocess.run([ff, "-y", "-loglevel", "error",
                        "-ss", "%.3f" % s0, "-i", final,
                        "-t", "%.3f" % du,
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                        "-c:a", "aac", "-avoid_negative_ts", "make_zero", out],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        hyo.append(hyou_gyou(i, s0, du, img, tx, daihon[i]))
        if (i + 1) % 40 == 0:
            say(u"  %d / %d" % (i + 1, len(rows)))
    # 先頭に、時刻表をどう組んだかを書いておく。
    # これが③だと「絵と文が合っていない」ではなく「音とずれている」が本当の問題。
    atama = [u"# 時刻表の作り方: " + JIKOKU[0]]
    for x in TARINAI:
        atama.append(u"# 足りない設定: " + x)
    io.open(os.path.join(fol, u"一覧.txt"), "w",
            encoding="utf-8-sig", newline="").write(
            u"\r\n".join(atama + hyo) + u"\r\n")
    say(u"できました: %s" % os.path.join(HERE, fol))
    say(u"  ファイル名の頭の番号が、画像割り当て.tsv の No と同じです。")
    say(u"  直したいものがあれば「7番の絵を変えて」のように番号で言えます。")


def main():
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--images", default=IMGDIR_DEFAULT)
    ap.add_argument("--figs", default=FIGDIR, help=u"図表スライドの置き場")
    ap.add_argument("--audio", default="merged.wav")
    ap.add_argument("--srt", default="subtitle.srt")
    ap.add_argument("--sec", type=float, default=3.0)
    ap.add_argument("--kuten", action="store_true", default=True,
                    help=u"句読点ごとに絵を変える(既定)")
    ap.add_argument("--no-kuten", dest="kuten", action="store_false",
                    help=u"文ごとに絵を変える(前までの動き)")
    ap.add_argument("--kuten-min", type=float, default=1.1,
                    help=u"句読点で割ったとき、これより短い切れ端は後ろにくっつける")
    ap.add_argument("--kuten-moji", type=int, default=0,
                    help=u"「、」で切るとき、1つがこの文字数を超えないようにする。"
                         u"0(既定)なら「、」ごとに切る。「。」はどちらでも必ず切る")
    ap.add_argument("--kuten-tsunagi", type=int, default=0,
                    help=u"この文字数以下の切れ端は、問答無用で後ろにくっつける。0(既定)なら何もしない")
    ap.add_argument("--enshutsu", default=u"演出.txt",
                    help=u"絵の切り替わりと効果音の設定ファイル")
    ap.add_argument("--no-fx", action="store_true",
                    help=u"演出(エフェクトと効果音)を入れない")
    ap.add_argument("--no-bgm", action="store_true",
                    help=u"BGM を入れない")
    ap.add_argument("--opening", default=None,
                    help=u"おすすめ紹介の回で、頭に付けるオープニングのフォルダ"
                         u"（無ければ 置き場所.txt の オープニング → 画像フォルダの隣の〜オープニング）")
    ap.add_argument("--no-opening", action="store_true", help=u"オープニングを付けない")
    ap.add_argument("--no-sumaho", action="store_true", help=u"スマホ用（確認用/スマホ用）を作らない")
    ap.add_argument("--bgm-dir", default=None,
                    help=u"おすすめ紹介の回で、作品ごとに当てる曲のフォルダ"
                         u"（無ければ 置き場所.txt の BGM → 画像フォルダの隣の BGM）")
    ap.add_argument("--cuts", action="store_true",
                    help=u"完成後、1枚ごとの短い動画を 確認用 に書き出す")
    ap.add_argument("--imageplan", default=IMGPLAN)
    ap.add_argument("--scout", action="store_true",
                    help=u"台本がどの話数にあたるかだけを調べる(動画は作らない)")
    ap.add_argument("--epmap", default=EPMAP,
                    help=u"話数マップ(どの話数に何があるか)")
    ap.add_argument("--catalog", default=CATALOG,
                    help=u"画像に何が写っているかの一覧")
    ap.add_argument("--no-rescale", action="store_true",
                    help=u"SRTを音声の長さに合わせる処理をしない")
    ap.add_argument("--no-snap", action="store_true",
                    help=u"音声の「間」に合わせる処理をしない")
    ap.add_argument("--script", default=u"台本_字幕用.txt", help=u"字幕に使う台本")
    ap.add_argument("--koe-daihon", default=None,
                    help=u"声用の台本をこの名前で書いて終わる（字幕の切れ目の「、」を「。」にした読み上げ用）")
    ap.add_argument("--tts", default=u"台本_読み上げ用.txt", help=u"読み上げ用の台本（--koe-daihon で使う）")
    ap.add_argument("--tts-script", default=u"台本_読み上げ用.txt",
                    help=u"実際に読み上げた台本(長さの見積もりに使う)")
    ap.add_argument("--no-parts", action="store_true",
                    help=u"1行ずつの音声を使わない")
    ap.add_argument("--no-audio-timeline", action="store_true",
                    help=u"音声から時刻表を作らず、subtitle.srt を使う")
    ap.add_argument("--lead", type=float, default=LEAD,
                    help=u"字幕を声の何秒前に出すか")
    ap.add_argument("--noise-db", type=int, default=-35, help=u"無音とみなす音量")
    ap.add_argument("--silence-len", type=float, default=0.22, help=u"無音とみなす長さ")
    ap.add_argument("--snap-tol", type=float, default=1.6, help=u"合わせにいく範囲(秒)")
    ap.add_argument("--fit", default="blur", choices=["blur", "contain", "cover"])
    ap.add_argument("--size", default="1920x1080")
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--crf", type=int, default=20)
    ap.add_argument("--jobs", type=int, default=0,
                    help=u"断片をいくつ並べて作るか(0=CPUの数)")
    ap.add_argument("--seg-preset", default="ultrafast",
                    help=u"断片のx264プリセット（--ato-de-yaku のときだけ。断片は途中の入れもの）")
    ap.add_argument("--ato-de-yaku", action="store_true",
                    help=u"前の作り方: 断片を作ったあとで、動画ぜんぶをもう一度書き出して字幕を焼く（比べる用）")
    ap.add_argument("--preset", default=None,
                    help=u"書き出しのx264プリセット(既定は 見た目.txt)")
    ap.add_argument("--out", default=u"完成.mp4")
    ap.add_argument("--no-folders", action="store_true",
                    help=u"フォルダ分けをせず、全部いちばん上に置く")
    ap.add_argument("--no-sub", action="store_true", help=u"字幕を焼き込まない")
    ap.add_argument("--font", default=None, help=u"既定は 見た目.txt のフォント")
    ap.add_argument("--sub-size", type=int, default=0, help=u"既定は 見た目.txt の大きさ")
    ap.add_argument("--mitame", default=MITAME_FILE, help=u"見た目の設定ファイル")
    ap.add_argument("--vertical", action="store_true",
                    help=u"縦動画(ショート/リール)にする。1080x1920 になります")
    ap.add_argument("--hook-sec", type=float, default=0.0,
                    help=u"冒頭の何秒かを、画面中央に大きく出す(ショート用)")
    ap.add_argument("--safe-bottom", type=float, default=0.0,
                    help=u"字幕を下から何割あけるか(縦は既定0.17)")
    ap.add_argument("--sub-chars", type=int, default=0, help=u"1行の文字数(既定は自動)")
    ap.add_argument("--overlay", default=OVERLAY)
    ap.add_argument("--credit", default=None, help=u"左上に出す引用元")
    ap.add_argument("--sub-lines", type=int, default=0, help=u"最大行数(既定は 見た目.txt)")
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--preview", nargs="?", const=-1.0, type=float,
                    help=u"字幕の見え方を1枚のPNGで確認する(秒を指定可)")
    ap.add_argument("--render", action="store_true")
    a = ap.parse_args()
    # ■ どのコードが走ったかを、必ず1行目に出す（2026-10-10）
    #
    # 本人の第6回を v150 で作り直してもらったら、絵の割り当てが
    # **1枚も変わっていなかった。** 指紋の行がその理由を言っていた。
    #
    #     画面表示.txt:8e4f774e10  →  画面表示.txt:c80d6d6033
    #
    # 変わったのは設定だけで、**kime（コードの指紋）は同じ**。
    # つまり作業フォルダの make_slideshow.py が古いままだった。
    # menu.ps1 の MakeVideo が Prepare を呼んでいなかったため
    # （メニューの 2 では、道具が入れ替わらない）。
    #
    # 掲示板に出した版と、実際に走った版が違う ──
    # これを**画面で確かめられなかった**ので、1往復まるごと無駄にした。
    # 以後、走ったコードの指紋を自分で名乗る。
    say(u"make_slideshow の版: kime:%s" % kime_kata_shirushi())
    try:
        _pv = u"パック版.txt"
        if os.path.exists(_pv):
            _t = io.open(_pv, encoding="utf-8-sig", errors="replace").read().strip()
            if _t:
                say(u"  パック: %s" % _t.split(u"\n")[0][:60])
    except Exception:
        pass

    os.chdir(HERE)
    # フォルダを用意して、入出力の場所をここで決めてしまう。
    # VOICEPEAK などは いちばん上 に書き出すので、どちらにあっても拾う。
    if not a.no_folders:
        shitaku()
        a.audio = sagasu(a.audio, OTO_DIR)
        a.srt = sagasu(a.srt, OTO_DIR)
        if not os.path.isabs(a.out) and os.sep not in a.out:
            a.out = os.path.join(DOUGA_DIR, a.out)
    # 見た目.txt は、字幕の割り方にも効くので、いちばん先に読む。
    # （--font などを付けたときだけ、コマンドのほうが勝つ）
    mi, mi_aru = load_mitame(a.mitame)
    tsunagi = a.kuten_tsunagi or int(mi[u"字幕の最短"])
    KOE_MIJIKA[0] = tsunagi
    _koe_p = os.path.join(HERE, KOE_FILE)
    _koe_ok, _koe_moto = koe_onaji(_koe_p, a.audio)
    KOE_MODE[0] = (not a.koe_daihon) and _koe_ok
    if KOE_MODE[0]:
        say(u"声用の台本（%s）で作った音声です。字幕は、声が必ず止まる切れ目の所だけで切ります" % KOE_FILE)
    elif not a.koe_daihon and os.path.exists(_koe_p):
        say(u"⚠ 声用の台本（%s）はありますが、いまの音声はそれで作られていません"
            u"（%s が%s）。" % (KOE_FILE, KOE_MOTO, u"違います" if os.path.exists(_koe_moto) else u"ありません"))
        say(u"  メニューの Z（または 1）で声を作り直すと、字幕の切れ目で声も一息つき、字幕が声に合います。"
            u"いまは前の作り方で字幕を置きます。")
    if a.koe_daihon:
        # 声を作る前に呼ぶ（メニューの 1・Z）。上の注記（koe_kiri_yotei）を読むこと
        # おすすめ紹介の回だけ（本人が選んだのはこの回の話。無職転生の回の読み方は変えない）
        _c_k, _ch_k = load_overlay(a.overlay) if os.path.exists(a.overlay) else (u"", [])
        if os.path.exists(a.koe_daihon):
            try:
                os.remove(a.koe_daihon)
            except Exception:
                pass
        if not any(wa_sakuhin_shou(t) for (_k, t, _e) in _ch_k):
            say(u"声用の台本: おすすめ紹介の回ではないので、読み上げ用をそのまま読みます")
            return
        if not (os.path.exists(a.script) and os.path.exists(a.tts)):
            say(u"声用の台本: %s か %s が無いので、読み上げ用をそのまま使います" % (a.script, a.tts))
            return
        n, kazu, nuke = koe_daihon_tsukuru(a.script, a.tts, a.koe_daihon, tsunagi)
        say(u"声用の台本を作りました: %s（%d段落・字幕の切れ目の「、」%d か所を「。」にして読ませます。"
            u"字幕の文字は「、」のまま）" % (a.koe_daihon, n, kazu))
        if nuke:
            say(u"  ⚠ 字幕用と読み上げ用で句読点の数が違う段落は、そのまま読みます: %s"
                % u"・".join(u"%s" % x for x in nuke[:10]))
        return
    if a.vertical and a.size == "1920x1080":
        a.size = "1080x1920"
    w, h = [int(x) for x in a.size.lower().split("x")]
    # つないでよい上限は、2行に折り返して読める文字数そのもの
    JIMAKU_UE[0] = jimaku_ue(w, h, mi, a.sub_chars or 0, a.sub_lines or 0)
    # 声の中に落ちた切れ目を消すときだけ使う、もう一段上の上限。
    # 見た目.txt の「字幕のつなぐ上限」。0 なら 1.22倍（font 84%）。
    try:
        _tu = int(mi.get(u"字幕のつなぐ上限") or 0)
    except Exception:
        _tu = 0
    JIMAKU_TSUNAGU[0] = max(JIMAKU_UE[0], _tu or
                            int(round(JIMAKU_UE[0] * 1.22)))
    tate = h > w
    if not a.safe_bottom:
        # 縦動画は下にアプリのボタンが重なるので、字幕を高めに置く
        # ■ 横動画は 見た目.txt の「字幕の下の余白」（2026-11-16・本人の指定）
        #   > 全体的に音声の字幕をもう少し位置を下に下げてください。
        #   > ただし文字が見切れないように注意をして。
        #   0.062（67px）→ 0.03（32px）。ふち（文字の 11.5%）と影を足しても
        #   画面の中に収まることを、1080p で1コマ書き出して確かめた（下に 26〜29px 残る）。
        try:
            _sb = float(mi.get(u"字幕の下の余白", 0.03))
        except Exception:
            _sb = 0.03
        a.safe_bottom = 0.17 if tate else max(0.015, min(0.2, _sb))

    if a.scout:
        # 話数調べは音声が無くてもできる
        log_start()
        imgs, _ = list_images(a.images, a.figs)
        # 人物ルール.txt を直したらすぐ効くように、毎回作り直す
        if not rebuild_epmap_from_catalog(a.catalog, a.epmap):
            say(u"画像カタログ.txt がありません。先にメニューの 8 を実行してください。")
        emap = load_epmap(a.epmap, imgs)
        if not os.path.exists(a.script):
            die(u"%s がありません。" % a.script)
        have = {}
        for k in imgs:
            if u"/" in k:
                f = k.split(u"/")[0]
                have[f] = have.get(f, 0) + 1
        scout_episodes(io.open(a.script, encoding="utf-8-sig", errors="replace").read(),
                       emap, counts=load_epmap_counts(a.epmap), have=have)
        log_save(u"話数しらべ.txt")
        return

    if not os.path.exists(a.audio):
        die(u"%s がありません。先に「音声を生成する.bat」を実行してください。" % a.audio)

    _cr_o, _ch_o = load_overlay(a.overlay) if os.path.exists(a.overlay) else (u"", [])
    OSUSUME[0] = any(wa_sakuhin_shou(t) for (_k, t, _e) in _ch_o)
    images, imgpath = list_images(a.images, a.figs, kakusu=OSUSUME[0])
    # 無地の絵の置き場所を教えておく（絵の一覧には入れない。MUJI の所を参照）
    imgpath[MUJI] = os.path.join(HERE, SONOTA_DIR, u"無地.png")
    _jirushi = os.path.join(HERE, SONOTA_DIR, OSUSUME_JIRUSHI)
    if OSUSUME[0]:
        osusume_matome(_ch_o, images)
        _onaji = koushiki_onaji_sagasu(_ch_o, images, imgpath)
        if KOUSHIKI_PIL_NAI[0]:
            say(u"⚠ Pillow が無いので、「1」と同じ絵を**大きさを変えたもの**までは見分けられません"
                u"（1バイトまで同じ写しだけ見分けます。pip install pillow で入ります）")
        if _onaji:
            say(u"「1」と中身が同じ絵が、別の名前で %d枚 ありました。「1」と同じに扱い、"
                u"作品の頭の1文のほかでは使いません:" % len(_onaji))
            for _k in _onaji[:8]:
                say(u"    %s" % _k)
        try:
            if not os.path.isdir(os.path.join(HERE, SONOTA_DIR)):
                os.makedirs(os.path.join(HERE, SONOTA_DIR))
            io.open(_jirushi, "w", encoding="utf-8").write(
                u"おすすめ紹介の回の目印です（make_slideshow.py が置きます）。\n"
                u"メニューはこれを見て、採点（miru_kekka.py）と 直す.py を飛ばします。\n")
        except Exception:
            pass
    elif os.path.exists(_jirushi):
        try:
            os.remove(_jirushi)
        except Exception:
            pass
    io.open(IMGLIST, "w", encoding="utf-8-sig", newline="").write(
        u"# %s の中にある画像 %d 枚\r\n" % (a.images, len(images)) + u"\r\n".join(images) + u"\r\n")

    # --- 割り当て表 ---
    have = os.path.exists(PLAN)
    stale = have and not plan_is_current(PLAN)
    # 指紋に入れ忘れると、そのファイルを直しても割り当て表が作り直されない。
    # merged.wav が抜けていたので、音声を録り直しても古い尺のまま使われ、
    # 字幕と音声がずれていた。見た目.txt も、同じ絵の上限や字幕の最短が
    # 割り当てに効くので入れる。
    # 画面表示_○○.txt も必ず入れること。
    # 章の行の4列目(その章がアニメの何話か)が、どの絵を選ぶかを決めるので、
    # ここを直したら割り当て表は作り直さないといけない。
    # 入れ忘れていたせいで、話数を書いても古い表が使われ、
    # 本人が その他/画像割り当て.tsv を手で消さないと効かなかった。
    srcs = [IMGPLAN, a.catalog, a.epmap, a.script, a.srt,
            a.audio, a.mitame, a.overlay, u"人物ルール.txt", BAMEN]
    fp_now = inputs_fingerprint(srcs)
    newer = None
    if have and not stale:
        fp_old = plan_fingerprint_of(PLAN)
        if fp_old and fp_old != fp_now:
            newer = u"元のファイル"
            say(u"元になるファイルが変わったので、絵の割り当てを作り直します。")
            for a1, b1 in zip(fp_old.split(), fp_now.split()):
                if a1 != b1:
                    say(u"    %s  →  %s" % (a1, b1))
        elif not fp_old:
            # 古い割り当て表には指紋が無い。日付で判断する。
            newer = plan_is_outdated(PLAN, srcs)
            if newer:
                say(u"%s のほうが新しいので、絵の割り当てを作り直します。" % newer)
        else:
            # ■ 作り直さないときは、その理由を必ず見せる（2026-10-08）
            #
            # 「直したのに動かない」が3回続き、そのたびに
            # **画面に手がかりが無いまま推測で原因を探した。**
            # 指紋が一致したから使い回したのなら、その指紋を出す。
            # 出していれば、どれが同じなのか一目で分かった。
            say(u"割り当て表の指紋が一致したので、前のものを使います。")
            say(u"    前回: %s" % fp_old[:120])
            say(u"    今回: %s" % fp_now[:120])
            say(u"  （作り直したいときは その他\\画像割り当て.tsv を消すか --plan）")
    if stale:
        bak = os.path.join(SONOTA_DIR, u"画像割り当て_旧.tsv")
        try:
            shutil.copy2(PLAN, os.path.join(HERE, bak))
            say(u"割り当て表が古い形式でした。%s に退避して作り直します。" % bak)
        except Exception:
            say(u"割り当て表が古い形式なので作り直します。")
        say(u"(絵の割り当ては 画像プラン.txt から復元されます)")
    # ■ @@全部おまかせ の旗は、**ここで先に読む**（2026-10-20）
    #
    # 旗は load_imageplan で立つ。ところがその関数は
    # 「割り当て表を作り直すとき」しか呼ばれない。
    # 使い回す回（指紋が一致した回）は呼ばれないので旗が立たず、
    # **差し替え.txt の24枚が、新しい割り当ての上に重ね塗りされた。**
    # 古い番号の指定と新しい割り当てという、混ぜてはいけない2つが混ざり、
    # 採点の「ひどい」が 3か所 → 10か所 に増えた（本人の v163 の回）。
    #
    # 旗の読み取りだけを前に出す。中身の解釈は今までどおり後ろでやる。
    if os.path.exists(a.imageplan):
        try:
            for _ln in io.open(a.imageplan, encoding="utf-8-sig",
                               errors="replace").read() \
                    .replace(u"\r\n", u"\n").split(u"\n"):
                if _ln.lstrip().startswith(u"@@全部おまかせ"):
                    _v = _ln.split(u"\t")[-1].strip() if u"\t" in _ln else u"はい"
                    ZENBU_OMAKASE[0] = _v not in (u"いいえ", u"no", u"0")
        except Exception:
            pass
    if a.render and have and not stale and not newer:
        pass
    elif (not have) or a.plan or stale or newer:
        total = audio_duration(a.audio)
        cues = []

        # ★ まず音声そのものから時刻表を作る(subtitle.srt に頼らない)
        if not a.no_audio_timeline and os.path.exists(a.script):
            script = io.open(a.script, encoding="utf-8-sig", errors="replace").read()
            spoken = None
            if os.path.exists(a.tts_script):
                spoken = io.open(a.tts_script, encoding="utf-8-sig", errors="replace").read()
            globals()["LEAD"] = a.lead
            # 台本と subtitle.srt の中身がずれていないか、まず必ず見る。
            # (1行ずつの音声が無いときでも、ずれていれば言う)
            if not a.no_parts:
                _pd0, _pn0 = find_part_audio(HERE, a.audio)
            else:
                _pn0 = []
            check_script_vs_srt(script, a.srt, _pn0)
            # ① 1行ずつの音声が残っていれば、それを使う(推測ゼロ)
            if not a.no_parts:
                pdir, pnames = find_part_audio(HERE, a.audio)
                if pnames:
                    say(u"1行ずつの音声を見つけました: %s に %d個" % (pdir, len(pnames)))
                    sils0 = detect_silences(a.audio, a.noise_db, 0.05)
                    # ① subtitle.srt の本文が台本と完全に一致するときだけ使う
                    got, note = timeline_from_parts_srt(
                        script, pdir, pnames, a.srt, total, sils0,
                        strict=True, noise_db=a.noise_db)
                    if got:
                        cues = got
                        JIKOKU[0] = u"① 音声＋subtitle.srt(本文一致) ＝ ずれません"
                        say(u"★ " + note)
                    else:
                        say(u"  (%s)" % note)
                        # ② subtitle.srt を使わず、音声の長さだけで組む(推測ゼロ)
                        got, note = timeline_from_parts(script, pdir, pnames, total, spoken)
                        if got:
                            cues = got
                            JIKOKU[0] = u"② 1行ずつの音声の実測 ＝ ずれません"
                            say(u"★ " + note)
                        else:
                            say(u"  (%s)" % note)
                            # ③ ここまで来たら、やむを得ず文字数で振り分ける
                            got, note = timeline_from_parts_srt(
                                script, pdir, pnames, a.srt, total, sils0,
                                noise_db=a.noise_db)
                            if got:
                                cues = got
                                JIKOKU[0] = (u"③ 文字数で振り分け ＝ ずれます"
                                             u"（台本と音声が合っていません）")
                                say(u"")
                                say(u"⚠ 台本と subtitle.srt が食い違うので、文字数で振り分けました。")
                                say(u"   字幕・絵の切り替わりが、音声と少しずれます。")
                                say(u"   台本を直したあとは、1 で音声を作り直してください。")
                                say(u"   (subtitle.srt も一緒に作り直されます)")
                                say(u"")

            sils = [] if cues else detect_silences(a.audio, a.noise_db, 0.05)
            if sils:
                cues, note = timeline_from_audio(script, sils, total, spoken)
                JIKOKU[0] = u"④ 音声の無音から推測 ＝ 少しずれることがあります"
                say(u"音声から時刻表を作りました: " + note)
            elif not cues:
                say(u"音声に「間」が見つかりませんでした。--noise-db -40 などをお試しください。")

        if not cues:
            cues = parse_srt(a.srt) if os.path.exists(a.srt) else []
            if cues:
                JIKOKU[0] = u"⑤ subtitle.srt の時刻をそのまま ＝ ずれることがあります"
                say(u"subtitle.srt から時刻を読みました(音声からは作れませんでした)。")
        from_audio = bool(cues) and not a.no_audio_timeline and os.path.exists(a.script)
        if cues and not from_audio and not a.no_rescale:
            srt_end = cues[-1][1]
            cues, k = rescale_cues(cues, total)
            if k != 1.0:
                say(u"字幕の終わり %s と音声の長さ %s が違ったので、%.3f倍に直しました。"
                    % (mmss(srt_end), mmss(total), k))
                say(u"  (これをしないと、後半ほど発話と字幕がズレます)")
        # ■ 錨にしてよいのは「本当に実測から来た切れ目」だけ（2026-10-06）
        #
        # 前は cues の切れ目を**全部**錨にしていた。
        # けれど cues には、1行ずつの音声から分かった段落の境目（実測）と、
        # その中で place_in_chunk が見当で置いた文の切れ目が混ざっている。
        # 見当のほうまで動かさないことにしていたので、
        # **そこで1.6秒ずれると、もう誰も直せなかった。**
        # しかもその段落の中の「、」は、ずれた切れ目を端にして割られるので、
        # 段落まるごとずれ、次の段落の頭で戻る ─ 本人の「その区間だけずれる」。
        #
        # いまは段落の境目だけを錨にし、文の切れ目も「、」と一緒に
        # koma_awase でまとめて本物の間へ寄せ直す。
        ikari = []
        if cues:
            if JIKKOKU_KUGIRI and IKARI_DANRAKU[0]:
                ikari = sorted(set(JIKKOKU_KUGIRI))
                say(u"錨は、1行ずつの音声から分かった段落の境目 %d か所だけにします"
                    u"（その中の文の切れ目は見当なので、あとで間に寄せ直します）"
                    % len(ikari))
            else:
                ikari = sorted(set([c[0] for c in cues] + [cues[-1][1]]))
        if cues:
            raw = len(cues)
            cues = refine_cues(cues, a.sec * 1.7, 30)
            if len(cues) > raw:
                say(u"字幕 %d本を、文の切れ目で %d本にほぐしました。" % (raw, len(cues)))

        if cues and not from_audio and not a.no_snap:
            sils = detect_silences(a.audio, a.noise_db, a.silence_len)
            if sils:
                cues, moved, worst = snap_to_silence(cues, sils, a.snap_tol, total)
                say(u"音声の「間」を %d箇所 見つけ、%d箇所の切れ目を実際の発話に合わせました。"
                    % (len(sils), moved))
                if worst > 0:
                    say(u"  いちばん大きかった補正: %.2f秒" % worst)
                # 合わせた結果、最後が音声より短い/長いときは末尾を伸ばす
                if cues and cues[-1][1] < total:
                    cues[-1] = (cues[-1][0], total, cues[-1][2])
                if cues:
                    ikari = sorted(set(ikari + [c[0] for c in cues]
                                       + [cues[-1][1]]))
            else:
                say(u"音声に「間」が見つかりませんでした(無音の判定を緩めるには --noise-db -40)。")
        slots = build_slots(cues, total, a.sec)
        if a.kuten:
            mae = len(slots)
            slots = split_by_kuten(slots, a.kuten_min, a.kuten_moji,
                                   tsunagi)
            if len(slots) != mae:
                say(u"句読点で割りました: %d枚 → %d枚 (1枚あたり %.1f秒)"
                    % (mae, len(slots), total / max(1, len(slots))))
                if KOMA_TSUKATTA[0] or KOMA_TSUKATTA[1]:
                    say(u"   そのうち %d枚は、1行ずつの音声で測った長さで割りました"
                        u"（残り %d枚は文字数）"
                        % (KOMA_TSUKATTA[0], KOMA_TSUKATTA[1]))
                if a.kuten_moji:
                    say(u"   「。」は必ず切り、「、」は %d文字を超えないように切っています。"
                        % a.kuten_moji)
                else:
                    say(u"   「。」と「、」ごとに切っています(--kuten-moji で変えられます)。")
                if tsunagi:
                    say(u"   %d文字以下、または %.1f秒未満の切れ端は、後ろにくっつけています。"
                        % (tsunagi, a.kuten_min))
        # --- 文字数で割った切れ目を、本物の「間」に寄せ直す ---
        # ここをやらないと、段落の頭だけ合っていて途中がずれる。
        # 実測の切れ目(錨)は動かさないので、合っていた所が崩れることはない。
        if slots and not a.no_snap:
            sils_k = detect_silences(a.audio, a.noise_db, 0.04)
            SILS_SAIGO[:] = sils_k
            if sils_k and KOE_MODE[0]:
                # 声用の台本の音声: 切れ目を長い間（「。」の間）にそのまま合わせ、錨にする
                kabe_k = (sorted(set(JIKKOKU_KUGIRI + ([ikari[-1]] if ikari else [])))
                          if JIKKOKU_KUGIRI else None)
                if kabe_k is not None:
                    # まず、1行ずつの音声で**測って**置く。測れなかった段落だけ下の DP へ
                    slots, n_j, aw_j, dan_j, nuke_j, mj_j = koe_kiri_jissoku(slots, JIKKOKU_KUGIRI)
                    if n_j:
                        say(u"声用の台本: 字幕の切れ目 %d か所を、1行ずつの音声の「。」の間で測って"
                            u"置きました（%d 段落。見当も寄せも使っていません）" % (n_j, dan_j))
                    elif not TSUKI_KATAMARI:
                        say(u"⚠ 声用の台本: 1行ずつの音声と merged.wav の声のかたまりが突き合わせ"
                            u"られなかったので、切れ目は声が止まった長い間に寄せています"
                            u"（ずれが残ることがあります。上の「突き合わせ」の行に理由があります）")
                    if nuke_j:
                        say(u"  測れなかった段落 %d 個は、声が止まった長い間に寄せます" % nuke_j)
                    if n_j and mj_j * 5 > n_j:
                        say(u"⚠ 声用の台本: 字幕の切れ目 %d か所のうち %d か所で、声がほとんど"
                            u"止まっていません。音声が 台本_読み上げ用_声.txt から作られていない"
                            u"かもしれません（メニューの Z で声を作り直してください）" % (n_j, mj_j))
                    kabe_k = sorted(set(kabe_k + aw_j))
                slots, ug_k, ic_k, aw_k = koe_kiri_awase(slots, ikari, sils_k, KOE_SAITAN[0],
                                                         kabe=kabe_k)
                if kabe_k is not None:
                    # 文の頭は動いたので、古い見当の時刻を錨から外して付け直す
                    ikari = sorted(set(kabe_k + aw_k))
                else:
                    ikari = sorted(set(list(ikari) + aw_k))
                say(u"声用の台本: 字幕の切れ目 %d か所を、声が止まった長い間に合わせました"
                    u"（動かしたもの %d か所・いちばん大きいもの %.2f秒）" % (len(aw_k), ug_k, ic_k))
            if sils_k:
                # ■ 「声の中に落ちている錨を、錨から外す」は測って悪かった
                #   （2026-10-15・**4つめの「動かす」失敗**。入れていない）
                #
                # 筋はこうだった。錨＝動かさない切れ目。いまの錨は cues の
                # 切れ目ぜんぶで、その中には place_in_chunk が**見当で置いた
                # 文の切れ目**も混ざっている。見当が当たっていれば固定して
                # 構わないが、**声の真ん中に落ちている見当は当たっていない。**
                # 固定すると寄せも消しも手が出せない。材料で数えたら、
                # 声の中に残った43か所のうち3か所がこれだった。
                #
                # 実測（1段目・実測54/54・乱数1〜3）
                #
                #   入れない … 最大 0.92 / 1.27 / 0.78   声の中 30/21/25
                #   外す     … 最大 1.76 / 1.27 / **2.67**  声の中 29/21/25
                #
                # **声の中は1枚も減らず、いちばん大きいずれが 3.4倍 に
                #   悪化した。** 錨を外すと koma_awase の自由区間が広がり、
                # ma_ni_yoseru がその中で遠くの「間」まで動かせてしまう。
                # 「当たっていないから外す」は、「外した先が当たる」とは
                # まったく別の話だった。**3枚のために 2.67秒 は払えない。**
                #
                # 道具（koe_no_naka_ka）は下に残してある。同じ直しを
                # 書き直さないために、この数字と一緒に置いておく。
                slots, ugoita, ichiban = koma_awase(slots, ikari, sils_k,
                                                    tol=min(a.snap_tol, 1.6))
                if ugoita:
                    say(u"文字数で割った切れ目 %d か所を、本物の「間」に合わせ直しました"
                        u"（いちばん大きいもの %.2f秒）" % (ugoita, ichiban))
                else:
                    say(u"文字数で割った切れ目は、すでに「間」と合っていました。")
                # 寄せても「間」に乗らなかった切れ目を消す（声の途中で
                # 切り替わるのを、推測で当てずに**消して**無くす）
                mae_kazu = len(slots)
                slots, keshita, nokori = koe_no_naka_tsunagu(
                    slots, sils_k, ikari, JIMAKU_UE[0], JIMAKU_TSUNAGU[0])
                if keshita:
                    say(u"声の途中に落ちていた切れ目 %d か所を消しました"
                        u"（%d枚 → %d枚。字幕はつながって2行になります）"
                        % (keshita, mae_kazu, len(slots)))
                else:
                    say(u"切れ目はすべて「間」に乗っていました。")
                if nokori.get(u"縮めてつないだ"):
                    say(u"  そのうち %d か所は、上限 %d文字 を超えて"
                        u"つなぎました（%d文字まで。その字幕だけ文字が"
                        u"少し小さくなります）"
                        % (nokori[u"縮めてつないだ"], JIMAKU_UE[0],
                           JIMAKU_TSUNAGU[0]))
                # 残ったものは、理由を必ず出す（言えないと次が直せない）
                nok = nokori.get(u"2行に入らない", 0)
                say(u"  残した切れ目: 錨 %d / 間の中 %d / 「。」のあと %d / "
                    u"つなげない %d（上限 %d文字）"
                    % (nokori.get(u"錨", 0), nokori.get(u"間の中", 0),
                       nokori.get(u"「。」のあと", 0), nok, JIMAKU_TSUNAGU[0]))
                # ■ 本人が**見ている字幕**で言う（2026-10-15・本人の指摘）
                #
                # 本人はいつも「この字幕のまま次の声が始まる」と、
                # **見えている字幕**を指して言う。
                # こちらの数字は「次の字幕の開始がずれている」と、
                # **1枚うしろ**の名前で出していた。だから
                #   > 「ずれ」の測定結果とも異なる
                # になった。同じものを指しているのに名前が違っていた。
                # ここは見えている側（切れ目の手前の字幕）で出す。
                naka_nok = nokori.get(u"声の中") or []
                if naka_nok:
                    say(u"  ⚠ 声の途中で切り替わったままの所が %d か所"
                        u"あります（下の字幕が出ているあいだに、"
                        u"次の声が始まります）:" % len(naka_nok))
                    for (t2, mae2, fu2, kei2) in sorted(
                            naka_nok, key=lambda x: -x[2])[:8]:
                        say(u"    %d:%02d  声の %.2f秒 中   「%s」%s"
                            % (int(t2) // 60, int(t2) % 60, fu2,
                               (mae2 or u"").strip()[:30],
                               (u"（つなぐと %d文字で入りません）" % kei2)
                               if kei2 else
                               # ■ **この文言が私を3回だました**（2026-10-19）
                               #
                               # ここは「錨だから消せない」という意味だが、
                               # 「段落の境目」と書いていた。ところが
                               # IKARI_DANRAKU=False のとき錨は**全部の字幕の頭**で、
                               # 段落の境目とは別物（本人の回は段落54個に対して錨99）。
                               #
                               # そのせいで「段落の境目の求め方が悪い」と3回
                               # 読みちがえ、正解と突き合わせたら段落の境目は
                               # 0.001秒 で合っていた。**直す所を間違えていた。**
                               # 言葉が正しくないと、原因まで間違える。
                               (u"（錨なので動かせません。"
                                u"錨＝%s）"
                                % (u"段落の境目だけ" if IKARI_DANRAKU[0]
                                   else u"**全部の字幕の頭**（段落の境目に限らない）"))))
                    # ■ 「入りません」だけでは直せない。**何をすれば消えるか**
                    #   （2026-10-18・本人の「ヒトガミの助言は」の件）
                    #
                    # つなぐと上限を大きく超える所は、台本を数文字削っても
                    # 届かない。本人の例は 69文字（上限44）だった。
                    #
                    #   「…ヒトガミの助言はすべて、」＋
                    #   「ルーデウスとロキシーの再会を邪魔するもので…ので、」
                    #
                    # ここは **「、」で切ったのに、声が止まっていない**所。
                    # 止まらない所に合わせ先は無いので、置き方では直らない。
                    # 直すなら台本側で、**その「、」を「。」にする。**
                    # 「。」なら読み上げが本当に止まるので、
                    #   ・声に本物の間ができて、切れ目がそこへ乗る
                    #   ・文が短くなって、つなぐ必要そのものが無くなる
                    # の両方が効く。削る文字数より、こちらのほうが確実。
                    tooi = [x for x in naka_nok
                            if x[3] and x[3] > JIMAKU_TSUNAGU[0] + 4]
                    if tooi:
                        say(u"    ↑このうち %d か所は、台本を削るには遠すぎます"
                            u"（上限 %d文字 に対して %d〜%d文字）。"
                            % (len(tooi), JIMAKU_TSUNAGU[0],
                               min(x[3] for x in tooi),
                               max(x[3] for x in tooi)))
                        say(u"      **その字幕の終わりの「、」を「。」に変える**のが"
                            u"いちばん確かです。")
                        say(u"      「。」なら読み上げが本当に止まるので、"
                            u"声に間ができて切れ目がそこに乗り、文も短くなります。")
                        say(u"      字幕用と読み上げ用の両方を直して、"
                            u"1（音声）から作り直してください。")
                    # ■ どこを何文字減らせばよいかを出す（2026-10-12）
                    #
                    # つなぐには上限に収まらないといけない。収まらなければ
                    # 消せない ＝ 声の途中で切り替わったまま残る。
                    # **台本から数文字減らすのが、いちばん確かで安い直し。**
                    # 本人のパソコンは触れないので、場所と文字数を渡す。
                    ue_ima = JIMAKU_TSUNAGU[0]
                    naka = sorted(nokori.get(u"中身") or [],
                                  key=lambda x: -(x[3] - ue_ima))
                    chikai = [x for x in naka if 0 < x[3] - ue_ima <= 4]
                    if chikai:
                        say(u"  このうち %d か所は、台本を %d〜%d文字 減らすだけで"
                            u"消えます（上限 %d文字）:"
                            % (len(chikai), chikai[-1][3] - ue_ima,
                               chikai[0][3] - ue_ima, ue_ima))
                        for (t2, a2, b2, kei) in chikai[:8]:
                            say(u"    %d:%02d  あと%d文字  「%s」＋「%s」= %d文字"
                                % (int(t2) // 60, int(t2) % 60,
                                   kei - ue_ima, a2, b2, kei))
                        say(u"    字幕用と読み上げ用の**両方**を同じだけ縮めて、"
                            u"1（音声）から作り直してください。")
                elif nok:
                    say(u"  ○ 残した所はどれも、声の切れ目（無音）の中です。")
                # ■ つなげずに残った所だけを、本物の「間」へ動かす
                #   （2026-10-15・似た直しを3回やめているので、違いは
                #     koe_no_naka_ugokasu の説明に書いてある）
                slots, ug, ug_ichi = koe_no_naka_ugokasu(slots, sils_k, ikari)
                if ug:
                    say(u"  つなげなかった切れ目のうち %d か所を、本物の「間」へ"
                        u"動かしました（いちばん大きいもの %.2f秒）"
                        % (ug, ug_ichi))
                # ■ 最後に、切れ目を「間の右端」へそろえる（2026-10-21）
                #
                # ここが本人の「音ズレ」の正体。詳しくは ma_no_migibata の
                # 説明に書いた。**間は合っていて、端を間違えていた。**
                # 声をまたがないので、これまでの寄せとは別の話。
                # ■ 乗せる間を、文字数の比で選び直す（2026-10-22）
                #   「間の右端」だけでは捕まらない所。詳しくは
                #   wariai_awase の説明に（本人の添付画像の 059）。
                slots, wa, wa_ichi = wariai_awase(slots, sils_k,
                                                  JIKKOKU_KUGIRI)
                if wa:
                    say(u"  切れ目 %d か所を、**文字数との釣り合い**で"
                        u"別の「間」へ乗せ直しました"
                        u"（いちばん大きいもの %.2f秒）" % (wa, wa_ichi))
                # ■ つなげない所は、切り口を別の「、」へずらす（2026-10-22）
                #   文は変えない。詳しくは ten_wo_zurasu の説明に。
                slots, tz, tz_ichi = ten_wo_zurasu(
                    slots, sils_k, JIMAKU_TSUNAGU[0],
                    mijika=max(6.0, float(mi.get(u"字幕の最短") or 6)))
                if tz:
                    say(u"  声の途中に残った切れ目 %d か所を、**同じ文の別の「、」**へ"
                        u"ずらしました（字幕の文字は変えていません／"
                        u"いちばん大きいもの %.2f秒）" % (tz, tz_ichi))
                    # ■ 上の一覧は、このずらしの**前**の状態（2026-10-22）
                    #   順番のせいで「台本を直してください」と出した所を
                    #   そのあと機械が直している。言わないと二度手間になる。
                    say(u"  ↑ 上の「声の途中で切り替わったまま」の一覧は、"
                        u"**このずらしの前**のものです。"
                        u"ずらした %d か所は直っているので、"
                        u"そこは台本を直さなくて構いません。" % tz)
                slots, mb, mb_ichi = ma_no_migibata(slots, sils_k, ikari=ikari)
                if mb:
                    say(u"  切れ目 %d か所を、入っている「間」の右端"
                        u"（次の声が出る %.2f秒前）へそろえました"
                        u"（いちばん大きいもの %.2f秒）"
                        % (mb, LEAD, mb_ichi))
                # ■ それでも声の中に残った切れ目を、見える間へ移す
                #   （2026-10-23・4回やめた直しとの違いは
                #     koe_no_naka_sukuu の上の注記に全部書いてある）
                slots, sk, sk_ichi, sk_shi = koe_no_naka_sukuu(
                    slots, sils_k, JIKKOKU_KUGIRI)
                if sk:
                    say(u"  声の中に残っていた切れ目 %d か所を、"
                        u"**本人の道具に見える「間」の右端**へ移しました"
                        u"（文字数との釣り合いで行き先を選びました／"
                        u"いちばん大きいもの %.2f秒）" % (sk, sk_ichi))
                    _miseru = os.environ.get(u"MS_SUKUU_SHOW") == u"1"
                    for (t3, s3, tx3, son3) in sk_shi[:(99 if _miseru else 8)]:
                        say(u"    %d:%02d → %d:%02d (%+.2f秒)  「%s」%s"
                            % (int(t3) // 60, int(t3) % 60,
                               int(s3) // 60, int(s3) % 60, s3 - t3,
                               tx3[:28],
                               (u"  [釣り合い %.3f]" % son3) if _miseru else u""))
                # ■ **最後の状態で、残っている所を言い直す**（2026-10-23）
                #
                # 上の「声の途中で切り替わったまま」の一覧は、つなぎの直後に
                # 出している。そのあと ten_wo_zurasu と koe_no_naka_sukuu が
                # いくつか直すので、**あの一覧は古い。**
                # 本人は毎回この一覧を見て台本を直すかどうかを決めるので、
                # 古い一覧を出したままにすると、直さなくてよい所を直させる。
                # ここで最後の slots で数え直して、**本当に残った所だけ**を言う。
                nokori2 = []
                for _q in range(1, len(slots)):
                    _t = slots[_q][0]
                    if any(abs(_t - _x) <= 0.06 for _x in (JIKKOKU_KUGIRI or [])):
                        continue        # 段落の境目は測ったもの
                    if koe_no_naka_ka(_t, sils_k):
                        nokori2.append((_t, (slots[_q - 1][2] or u"").strip(),
                                        (slots[_q][2] or u"").strip()))
                if nokori2:
                    say(u"")
                    say(u"⚠ **ここまでやっても声の途中で切り替わる所が %d か所**"
                        u"残りました（最後の状態で数え直したもの）:"
                        % len(nokori2))
                    _kot = dict((round(x[0], 2), x) for x in SUKUU_KOTOWARI)
                    for (_t, _mae, _ato) in nokori2[:8]:
                        say(u"    %d:%02d  「%s」→「%s」"
                            % (int(_t) // 60, int(_t) % 60,
                               _mae[-18:], _ato[:18]))
                        # ■ **なぜ動かせなかったか**を数字で添える
                        #   （7回外しているので、次は推測で直さない）
                        _k = _kot.get(round(_t, 2))
                        if not _k:
                            continue
                        _, _, _m2, _a2, _n2 = _k

                        def _iu(x):
                            if not x:
                                return u"無し"
                            return (u"%+.2f秒 先に間（釣り合い %s・尺 %.2f）"
                                    % (x[0],
                                       (u"%.2f" % x[1]) if x[1] is not None
                                       else u"測れず", x[2]))
                        say(u"        近い間: 手前 %s ／ 先 %s"
                            % (_iu(_m2), _iu(_a2)))
                    say(u"   ここは**読み上げがその「、」で止まっていません。**")
                    say(u"   止まっていない所に合わせ先が無いので、"
                        u"置き方ではもう直りません。")
                    say(u"   直すなら台本側で、上の「→」の**手前の字幕の"
                        u"終わりの「、」を「。」に変えてください。**")
                    say(u"   「。」なら読み上げが本当に止まるので、"
                        u"声に本物の間ができて、切れ目がそこへ乗ります。")
                    say(u"   字幕用と読み上げ用の**両方**を直して、"
                        u"1（音声）から作り直してください。")
                elif sk or tz:
                    say(u"  ○ 声の途中で切り替わる所は、"
                        u"**最後の状態では残っていません。**")
                # ■ 短すぎる字幕を名指しで出す（2026-10-12・本人の「と、」）
                #
                # 本人「「と、」だけの字幕があります。ここはそもそも台本が
                #       悪いと思うので一部修正し、こんな中途半端な切り方は
                #       無くしてください。」
                #
                # 見た目.txt の「字幕の最短」は 6文字で、短い切れ端は
                # 後ろ（無ければ前）にくっつけている。**それでも残るのは、
                # その切れ端が1段落まるごとを占めているとき。**
                # くっつける相手が段落の中に無く、段落をまたぐと時刻が動く
                # （段落の境目は錨）。だから**機械では直せない。**
                # 直すのは台本側なので、場所を名指しで渡す。
                try:
                    mijika_ue = max(6, int(mi.get(u"字幕の最短") or 6))
                except Exception:
                    mijika_ue = 6
                chibi = [(q, x) for q, x in enumerate(slots)
                         if 0 < disp_len((x[2] or u"").strip()) <= mijika_ue]
                if chibi:
                    say(u"  ※ %d文字以下の字幕が %d か所あります。"
                        u"**台本を直さないと消えません**"
                        u"（その切れ端だけで1段落になっているため、"
                        u"くっつける相手が段落の中にありません）:"
                        % (mijika_ue, len(chibi)))
                    for (q, x) in chibi[:8]:
                        say(u"    %d:%02d  「%s」"
                            % (int(x[0]) // 60, int(x[0]) % 60,
                               (x[2] or u"").strip()))
                    say(u"    前後の文につないで1段落にまとめ、"
                        u"1（音声）から作り直してください。")
                # ■ 「最後に全部の切れ目を声の始まりへ合わせ直す」は
                #   測って悪かったので入れていない（2026-10-11・koe_ni_awaseru）
                #
                #   何もしない    最大 1.09/1.27/1.00秒  0.45秒超 5%/4%/2%
                #   全部動かす    最大 1.36/1.29/1.41秒          5%/6%/3%
                #   声の中だけ    （同じ数字）
                #
                #   「、」の7割は声が止まらない所なので、そこに**正しく**
                #   置かれている切れ目まで近くの「間」へ引きずられる。
                #   関数は残してあるが、呼んでいない。
            else:
                say(u"音声に「間」が見つからず、切れ目は文字数のままです"
                    u"（--noise-db -40 で緩められます）。")

        picked = images
        if os.path.exists(a.imageplan):
            rules, default, focus = load_imageplan(a.imageplan)
            # ■ 全部おまかせは「空にする」ではなく「当て方.txt に差し替える」
            #   （2026-10-19・本人の「割り当てはイマイチ」）
            #
            # v162 では rules を**空にした。** そのせいで 192枚ぜんぶが
            # 画像プランの `*`（既定の3タグ）に落ち、候補が数枚しか無くなって
            # **同じ絵が5回出た**（使いすぎ 27→54か所・点数 97→94）。
            # 「本人の指定を使わない」と「何も見ないで選ぶ」は別のこと。
            #
            # 当て方.txt は本人の27件の直しから起こした**法則性そのもの**で、
            # 414行ある。1枚ずつの指定ではなく「この言葉にはこういう絵」
            # という規則なので、字幕の切り方が変わってもずれない。
            # プラン下書き.py がこれで画像プランを作っている。その元を直に使う。
            if OSUSUME[0]:
                # 当て方.txt は無職転生の言葉の規則。タグだけの行も、絵に説明が無いので
                # 当たらない。残すのは #公式・手で書いた絵・@ の行だけ。
                _mae = len(rules)
                rules = [r for r in rules
                         if any(f == KOUSHIKI or not f.startswith(u"#") for f in r[1])]
                say(u"画像プランのうち %d行を使います（#公式・手で書いた絵）。タグだけの %d行は、"
                    u"絵に説明が無い回なので使いません" % (len(rules), _mae - len(rules)))
            elif ZENBU_OMAKASE[0]:
                _ate = os.path.join(HERE, u"当て方.txt")
                if os.path.exists(_ate):
                    _r2, _d2, _f2 = load_imageplan(_ate)
                    # ■ #公式 の行だけは残す（2026-11-10・本人の指定）
                    #
                    # 作品の頭の1文を公式画像にするのは**本人の指定**で、
                    # 「おまかせ」で捨ててよいものではない。当て方.txt には
                    # @@話数 が無いので、ここで落とすと黙って消える
                    # （「パックに何か足したら必ず2か所」と同じ落とし穴）。
                    _kou = [r for r in rules if KOUSHIKI in r[1]]
                    say(u"@@全部おまかせ: 画像プランの1行ずつの指定 %d行は使わず、"
                        u"当て方.txt の %d行の規則で当てます"
                        u"（@@話数 と * と #公式 %d行はそのまま）"
                        % (len(rules), len(_r2), len(_kou)))
                    rules = _kou + _r2
                else:
                    say(u"@@全部おまかせ: 当て方.txt が見つかりません。"
                        u"画像プランの指定をそのまま使います（%d行）" % len(rules))
            rules, default = plan_code_naosu(rules, default, images)
            if rules or default or OSUSUME[0]:
                # おすすめ紹介の回は、画像カタログ・話数マップを読まない（どちらも無職転生の
                # もので、この回の絵には1行も当たらない）
                cat = {} if OSUSUME[0] else load_catalog(a.catalog, images)
                emap = {} if OSUSUME[0] else load_epmap(a.epmap, images)
                _c0, chaps_for_assign = load_overlay(a.overlay) \
                    if os.path.exists(a.overlay) else (u"", [])
                # 本人の選び直し（掲示板の「修正を決定」がためた物・パックから その他 に届く）。おすすめ紹介の回だけ
                MANABI[0] = (manabi_yomu(os.path.join(HERE, SONOTA_DIR, MANABI_NA)) or None) if OSUSUME[0] else None
                picked = assign_images(slots, images, rules, default, cat,
                                       emap, focus, mitame=mi,
                                       chaps=chaps_for_assign)
                if OSUSUME[0]:
                    _an, _ak, _ame = 0, 0, None    # 挨拶のロキシーは無職転生の回だけ
                else:
                    picked, _an, _ak, _ame = aisatsu_pin(slots, picked, cat,
                                                         images, focus)
                if _ame:
                    say(u"⚠ 挨拶の絵: %s" % _ame)
                elif _ak:
                    say(u"挨拶の字幕 %d枚は %s の絵にします（本人の指定・必ず）"
                        u"%s" % (_ak, AISATSU_HITO[0],
                                 u"／%d枚を当て直しました" % _an if _an
                                 else u"／すでに当たっていました"))
        write_plan(PLAN, slots, picked, fp_now)
        _mj = write_danraku_tsukurikata(os.path.join(HERE, KAKUNIN_DIR))
        if DANRAKU_TSUKURIKATA:
            say(u"確認用/時刻の作り方.txt を書きました（段落 %d個）。"
                u"%s" % (len(DANRAKU_TSUKURIKATA),
                         u"うち %d個は**文字数で割っています**（ここが怪しい所です）。"
                         u"ずれ.txt と並べて貼ってください。" % _mj if _mj
                         else u"ぜんぶ実測で割れています。"))
        # ■ 段落ごとでは、本人の ずれ.txt の行を指せなかった（2026-10-21）
        #   1枚ずつの表も書く。詳しくは write_jikoku_kuwashiku の説明に。
        _ku = write_jikoku_kuwashiku(os.path.join(HERE, KAKUNIN_DIR), slots,
                                    SILS_SAIGO, None)
        if slots:
            say(u"確認用/時刻の作り方_字幕ごと.txt を書きました（字幕 %d枚）。"
                u"%s" % (len(slots),
                         u"うち %d枚は「間の右端」に乗っていません"
                         u"（＝ずれが出る所）。ずれ.txt と並べて貼ってください。"
                         % _ku if _ku
                         else u"ぜんぶ「間の右端」に乗っています（ずれ 0.00）。"))
        # ■ 数えるのは**いちばん最後**（2026-10-09・検査が嘘をついたので移した）
        #
        # refine_cues の出口で数えていたら、そのあとで切り直す工程があって、
        #     ○ 字幕はすべて「。」か「、」の所で切れています
        # と出しながら「ルーデウスとロキシーの間に生まれる子供を」が残っていた。
        # **途中で数えても、後ろで変わればそれまで。**
        # 出来上がった割り当て表そのものを数える。
        _hon = [x for x in slots if (x[2] or u"").strip()]
        KUTEN_NASHI[0] = sum(
            1 for i, x in enumerate(_hon)
            if i < len(_hon) - 1 and x[2].strip()[-1] not in u"。！？、")
        say(u"音声 %s / 画像 %d枚 / 区切り %d枚ぶん" % (mmss(total), len(images), len(slots)))
        if KUTEN_NASHI[0]:
            say(u"⚠ 句読点の無い所で切った字幕が %d枚あります。"
                u"そこは声が止まらないので必ずずれます。" % KUTEN_NASHI[0])
            for i, x in enumerate(_hon):
                if i < len(_hon) - 1 and x[2].strip()[-1] not in u"。！？、":
                    say(u"     %s" % x[2].strip()[:34])
        else:
            say(u"○ 字幕はすべて「。」か「、」の所で切れています"
                u"（声が止まらない所では切っていません）")
        say(u"割り当て表を書き出しました: " + os.path.join(HERE, PLAN))
        if a.plan:
            say(u"中身を確認し、必要なら画像の列を直してから「動画を作る.bat」を実行してください。")
            return
    else:
        say(u"既存の割り当て表を使います: " + PLAN + u"(作り直すときは --plan)")
        JIKOKU[0] = (u"⑥ 前回の割り当て表をそのまま使用"
                     u" ＝ 音声を録り直していれば、ずれます")

    rows = read_plan(PLAN)

    # --- 画像の列に短い番号(3-11-056)が書かれていたら、絵の名前に直す ---
    # 本人が表を直すときは、長いファイル名を打つより番号のほうが速い。
    naoshita, fumei = 0, []
    for i, (du, img, tx) in enumerate(rows):
        if img.startswith(u"@@") or img in imgpath or os.path.isabs(img):
            continue
        if u"/" in img and not code_norm(img):
            continue
        atta = code_to_img(img, images)
        if atta:
            rows[i] = (du, atta, tx)
            naoshita += 1
        elif code_norm(img):
            fumei.append(u"%d番の %s" % (i + 1, img))
    if naoshita:
        say(u"割り当て表の短い番号 %d個を、絵に読みかえました" % naoshita)
    # ■ 「無い」だけでは直せない。**何番まであるか**を言う（2026-10-15）
    #
    # 本人の 差し替え.txt の 9番「3-11-131」は、第11話に 69枚しか無いので
    # 当たらない。前は「ありません」だけ出していたので、
    # **本人はいくつに直せばよいか分からなかった**（2版ぶん残った）。
    for t in fumei:
        tsuika = u""
        ke = code_norm(t.split()[-1])
        if ke:
            onaji = [img_code(k) for k in images]
            ban = sorted(int(c.split(u"-")[2]) for c in onaji
                         if c and c.startswith(u"%d-%02d-" % (ke[0], ke[1])))
            if ban:
                tsuika = (u"（%d-%02d は %03d 番までです。いまは %03d 番）"
                          % (ke[0], ke[1], ban[-1], ke[2]))
            else:
                tsuika = u"（%d-%02d という話数のフォルダがありません）" % (ke[0], ke[1])
        say(u"  × " + t + u" に当たる絵が画像フォルダにありません" + tsuika)

    # --- 番号で指定された差し替えを当てる（本人の指定がいちばん上） ---
    # 本人が読む番号は 確認用/一覧.txt と コマ一覧（章カードも1コマ）なので、
    # ここで同じ番号にそろえてから当てる。
    en = load_enshutsu(a.enshutsu)
    DAIJI[0] = bool(en.get("daiji", True))
    _credit0, chaps0 = load_overlay(a.overlay) if os.path.exists(a.overlay) \
        else (u"", [])
    kaado = card_basho(rows, chaps0) \
        if (en.get("card") and chaps0 and not a.no_fx) else []
    ban, card_ban = toshi_bangou(rows, kaado)
    # ① 機械のおまかせ（直す.py が当てたもの）を先に当てる
    # おすすめ紹介の回は 直す.py を回さないので、おまかせ.txt も読まない
    # （前の回の番号で留めた絵を、字幕の切り方が変わった回に当ててしまう）
    oma = {} if (ZENBU_OMAKASE[0] or OSUSUME[0]) \
        else load_sashikae(os.path.join(HERE, OMAKASE), images)
    if ZENBU_OMAKASE[0] and os.path.exists(os.path.join(HERE, OMAKASE)):
        say(u"@@全部おまかせ: おまかせ.txt を**使いません**（番号で留めてあるため）")
    if oma:
        n2 = 0
        for no, img2 in sorted(oma.items()):
            if no in ban:
                du, _m3, tx3 = rows[ban[no]]
                rows[ban[no]] = (du, img2, tx3)
                n2 += 1
        say(u"おまかせ.txt のとおり %d枚を当てました（機械が選んだもの）" % n2)
        say(u"  気に入らない所は 確認用/直す_01.png を見て、差し替え.txt に数字を。")

    # ② 本人の指定。こちらがいちばん上なので、おまかせを上書きする
    sashi_moji = {}
    irekae_torikomu()
    if ZENBU_OMAKASE[0]:
        kae = {}
        if os.path.exists(os.path.join(HERE, SASHIKAE)):
            say(u"@@全部おまかせ: 差し替え.txt を**使いません**"
                u"（消してはいません。旗を外せば次からまた効きます）")
    else:
        kae = load_sashikae(os.path.join(HERE, SASHIKAE), images,
                            moji=sashi_moji)
    # ■ 番号だけの行は、**前の回の控え**で文に直してから当てる
    #   （2026-10-23・本人の指示。詳しくは HIKAE の上の注記）
    #
    # > 私が前割り当てたものとは字幕の長さが変わっていることから
    # > そのまま使うとおかしいことになるため、そこは使わずに
    # > すべてあなたが割り当ててください。
    #
    # 控えが無い回（この仕組みを入れた最初の回）は、番号だけの行を
    # **ぜんぶ使わない。** 本人の指示がそのまま叶う形になる。
    hikae = load_bangou_hikae()
    hikae_kara = set()          # 控えの文で留め直した番号（落とす判断に使う）
    kazu_dake = [no for no in sorted(kae)
                 if not (sashi_moji.get(no) or u"").strip()]
    if kazu_dake and not hikae:
        for no in kazu_dake:
            del kae[no]
        say(u"差し替え.txt の **番号だけの指定 %d か所は使いません。**"
            % len(kazu_dake))
        say(u"  字幕の切り方が変わると番号は全部ずれるので、"
            u"そのまま当てると隣の絵になります。")
        say(u"  この回は機械が当てます（本人の指示）。"
            u"この回から %s に番号と字幕の文を控えるので、"
            u"次の回からは番号だけでも正しい字幕に付いていきます。" % HIKAE)
        say(u"  いますぐ効かせたいときは、差し替え.txt の3列目に"
            u"その字幕の文を入れてください。")
    elif kazu_dake:
        tsuita, kieta = 0, []
        hikae_kara.update(x for x in kazu_dake if (hikae.get(x) or u"").strip())
        for no in kazu_dake:
            tx3 = (hikae.get(no) or u"").strip()
            if tx3:
                sashi_moji[no] = tx3
                tsuita += 1
            else:
                kieta.append(no)
        for no in kieta:
            del kae[no]
        if tsuita:
            say(u"差し替え.txt の番号だけの指定 %d か所を、"
                u"前の回の控え（%s）の字幕の文で留め直します。"
                % (tsuita, HIKAE))
        if kieta:
            say(u"  このうち %d か所は控えに無い番号でした。"
                u"番号は当てにならないので使いません: %s"
                % (len(kieta), u", ".join(u"%d番" % x for x in kieta[:10])))
    # ■ 字幕の文が書いてあれば、**番号ではなく文で留める**（2026-10-12）
    #
    # 本人「元々私が指定した時とは字幕の長さが変わっているため、
    #       私の指定した内容と字幕がリンクしていない部分があります」
    # 番号は動く目印なので、文があるならそちらを信じる。
    if sashi_moji:
        utsushita = []
        naoshi = {}
        kie2 = []
        nai_bun = []
        for no, img2 in sorted(kae.items()):
            saki = moji_de_sagasu(sashi_moji.get(no), rows, ban, no)
            if saki is None and no in hikae_kara:
                # 控えから入れた文が、いまの字幕のどこにも無い。
                # ＝ 切り方が変わって消えた所。番号で当てると隣になる。
                kie2.append(no)
                continue
            # ■ 3列目に字幕の文が書いてあるのに、いまの台本のどこにも無い（2026-11-18）
            #
            #   前は番号のまま当てていた。台本を書き直すと、その番号には**別の字幕**が来る。
            #   本人の動画で、入れ替え表で選んだニセコイの絵が、台本の書き直しのあとで
            #   IS の「本作の魅力は」の字幕に当たっていた（右上は IS・左上はニセコイの ©）。
            #   文で留められないものは使わない（短い3列目＝絵の説明は、今までどおり番号で当てる）。
            _tx4 = (sashi_moji.get(no) or u"").strip()
            if saki is None and _tx4 and disp_len(_tx4) >= 8:
                nai_bun.append((no, _tx4))
                continue
            if saki is None or saki == no:
                naoshi[no] = img2
                continue
            naoshi[saki] = img2
            utsushita.append((no, saki, sashi_moji.get(no)))
        mijika = [(no, sashi_moji[no]) for no in sorted(sashi_moji)
                  if sashi_moji[no] and disp_len(sashi_moji[no]) < 8
                  and not any(sashi_moji[no] == (rows[ban[n2]][2] or u"").strip()
                              for n2 in ban)]
        if mijika:
            say(u"差し替え.txt の3列目が短すぎて、字幕の文として使えません"
                u"（番号で当てます）:")
            for (no, tx3) in mijika[:6]:
                say(u"  %3d番の3列目 「%s」 … 字幕の文を入れてください" % (no, tx3))
        if utsushita:
            say(u"字幕の切り方が変わっていたので、指定を文で留め直しました:")
            for (mae2, ato2, tx3) in utsushita:
                say(u"  %3d番 → %3d番  「%s」" % (mae2, ato2, (tx3 or u"")[:26]))
        if kie2:
            say(u"前の回の字幕が **いまはもう無い** %d か所は使いません"
                u"（切り方が変わって消えた所。番号で当てると隣の絵になります）:"
                % len(kie2))
            for no in kie2[:8]:
                say(u"  %3d番  「%s」" % (no, (hikae.get(no) or u"")[:26]))
        if nai_bun:
            say(u"差し替え.txt の %d か所は、書いてある字幕の文が **いまの台本にありません**。"
                u"番号で当てると別の字幕の絵になるので使いません:" % len(nai_bun))
            for (no, tx4) in nai_bun[:8]:
                say(u"  %3d番  「%s」" % (no, tx4[:26]))
            say(u"  台本を書き直したあとに残った選び方です。入れ替え表で選び直してください。")
        kae = naoshi
    tsukatta_no = []
    if kae:
        kaeta = 0
        betsu = []
        if OSUSUME[0]:
            _shou4 = shou_no_wasuu(rows, chaps0)
            _fol4 = sorted(set(k.split(u"/")[0] for k in images if u"/" in k))
        for no, img2 in sorted(kae.items()):
            # ■ おすすめ紹介の回は、**その章の作品ではない絵**を当てない（2026-11-18）
            #   決めごと「その作品の絵しか出さない」。入れ替え表もその章の作品の絵しか
            #   出さないので、ここへ来るのは番号や文の取り違えだけ。
            if OSUSUME[0] and no in ban and img2 and u"/" in img2 and img2 != MUJI:
                _s4 = _shou4[ban[no]] if ban[no] < len(_shou4) else u""
                if _s4:
                    _fs4 = fol_ate(_s4.split(u" / "), _fol4)
                    if img2.split(u"/")[0] not in _fs4:
                        betsu.append((no, img2, _s4))
                        continue
            if no in card_ban:
                say(u"  差し替え: %d番は章タイトルのカード「%s」です。"
                    u"ここは入れ替えられません" % (no, card_ban[no]))
                continue
            if no not in ban:
                say(u"  差し替え: %d番はありません（いちばん大きい番号は %d）"
                    % (no, max(ban) if ban else 0))
                continue
            i = ban[no]
            du, _mae2, tx2 = rows[i]
            rows[i] = (du, img2, tx2)
            TE_IDX.add(i)
            # 当たった先の人が合っているかを、その場で見せる。
            # 合っていなければ「番号がずれたまま」の合図になる。
            shirase = u""
            try:
                setsu2 = (catalog or {}).get(img2) or u""
                utsu = [c for c in CHARACTERS if c in setsu2]
                hoshii3 = set()
                for c in (bunmyaku_hito(slots, i, {}) or []):
                    hoshii3.add(c)
                    hoshii3.update(ONAJI_HITO.get(c, []))
                if utsu and hoshii3 and not any(c in hoshii3 for c in utsu):
                    shirase = u"   ← 人がちがいます（絵は %s / セリフは %s）" \
                        % (u"・".join(utsu[:2]),
                           u"・".join(list(hoshii3)[:2]))
            except Exception:
                pass
            say(u"  差し替え: %3d番「%s」→ %s%s"
                % (no, (tx2.strip() or u"（セリフなし）")[:22],
                   img_code(img2) or img2, shirase))
            kaeta += 1
            tsukatta_no.append(no)
        say(u"差し替え.txt のとおり %d枚を入れ替えました（番号で指定されたもの）" % kaeta)
        if betsu:
            say(u"⚠ 差し替え.txt の %d か所は、**その章の作品ではない絵**なので当てませんでした:"
                % len(betsu))
            for (no, img2, s4) in betsu[:8]:
                say(u"  %3d番  %s  ← この字幕は「%s」の章です" % (no, img2, s4[:24]))
    elif not os.path.exists(os.path.join(HERE, SASHIKAE)):
        io.open(os.path.join(HERE, SASHIKAE), "w", encoding="utf-8",
                newline="\r\n").write(SASHIKAE_ATAMA)

    # おすすめ紹介の回は、採点の代わりに「その作品の絵だけか」をここで数える
    # ■ 差し替え（入れ替え表）の**あと**で数える（2026-11-18・本人の画面）
    #   前は差し替えの前で数えていたので、差し替えで IS の章に入ったニセコイの絵を
    #   見ないまま「○ どれもその作品の絵だけ」と言っていた。
    if OSUSUME[0]:
        _soto = osusume_kakunin(rows, chaps0, images)
        if _soto:
            say(u"⚠ 作品の章に、別の作品の絵が %d枚 入っています:" % len(_soto))
            for (_i, _img, _tx) in _soto[:8]:
                say(u"    %-40s ← %s" % ((_tx or u"").strip()[:20], _img))
        else:
            say(u"○ 作品の章は、どれもその作品の絵だけを使っています（採点の代わりに数えました）")
        # 「1」は作品の頭の1文だけ・「1」のある作品は頭に必ず（2026-11-18）
        _ds = daiji_basho(rows, chaps0)
        _dai = set(j for (s0, e0, _t, _s, _c) in _ds for j in range(s0, e0 + 1))
        _kso = [j for j, (_d, im, _t) in enumerate(rows) if wa_koushiki(im) and j not in _dai]
        _fol0 = sorted(set(k.split(u"/")[0] for k in images if u"/" in k))
        _ep1 = dict((t, eps) for (_k, t, eps) in chaps0)
        _nuke = [sk for (s0, e0, t, sk, _c) in _ds
                 if koushiki_e(fol_ate(_ep1.get(t) or [], _fol0), images)
                 and not any(wa_koushiki(rows[j][1]) for j in range(s0, e0 + 1))]
        if _kso:
            say(u"⚠ 作品の頭の1文ではない所に「1」が %d枚 あります: %s"
                % (len(_kso), u" / ".join(u"%s（%s）" % (rows[j][1], (rows[j][2] or u"").strip()[:12])
                                          for j in _kso[:5])))
        if _nuke:
            say(u"⚠ 「1」があるのに、作品の頭の1文に入っていない作品: %s" % u" / ".join(_nuke))
        if not _kso and not _nuke:
            say(u"○ 「1」は作品の頭の1文だけで、「1」のある作品は %d作品とも頭に入っています"
                % sum(1 for (s0, e0, _t, _s, _c) in _ds
                      if any(wa_koushiki(rows[j][1]) for j in range(s0, e0 + 1))))


    # ■ この回の 番号 → 字幕の文 を控える（2026-10-23）
    #
    # 本人が差し替えの番号を読むのは、この番号づけ（章カードも1コマ）。
    # **次の回に字幕の切り方が変わっても、この控えがあれば文で留め直せる。**
    # 番号だけの指定が黙って隣の絵に当たる事故は、これで終わりにする。
    # 実際に当てた差し替えの番号を、採点のために残す（上の注記）
    try:
        if not os.path.isdir(os.path.join(HERE, SONOTA_DIR)):
            os.makedirs(os.path.join(HERE, SONOTA_DIR))
        io.open(os.path.join(HERE, TSUKATTA), "w",
                encoding="utf-8-sig", newline="\r\n").write(
                u"\r\n".join(
                    [u"# make_slideshow が**実際に当てた**差し替えの番号。",
                     u"# 採点(miru_kekka.py)はこれを見て「手で選んだ絵」を数えます。",
                     u"# 自動で作り直されるので、手で直す必要はありません。"]
                    + [u"%d" % x for x in sorted(tsukatta_no)]) + u"\r\n")
    except Exception:
        pass
    _hk = write_bangou_hikae(rows, ban)
    if _hk:
        say(u"%s に 番号と字幕の文 %d行を控えました"
            u"（次の回も番号だけの差し替えが正しい字幕に付いていきます）"
            % (HIKAE, _hk))

    # --- 挨拶は**いちばん最後**に押さえる（2026-10-20・本人の指定）---
    #
    #   > 「どうもこんにちわかさです。」の毎回の挨拶の部分だけは
    #   >  必ずロキシーの画像をあてるようにしてください
    #
    # v163 では assign_images の直後に押さえていたが、そのあとで
    # **差し替え.txt の 2番（3-12-044＝老デウス）が上書きしていた。**
    # 本人の一覧にそのまま出ていた（002 → Ⅲ12/044）。
    # 「必ず」なので、差し替えより後、ここに置く。
    if not OSUSUME[0] and any(any(x in (r3[2] or u"") for x in AISATSU) for r3 in rows):
        _hito = AISATSU_HITO[0]
        _cat = load_catalog(a.catalog, images) \
            if os.path.exists(a.catalog) else {}
        _kou = [k for k in images if _hito in (_cat.get(k) or u"")]
        if not _kou:
            say(u"⚠ 挨拶の絵: カタログに「%s」の絵が1枚もありません" % _hito)
        else:
            def _aisatsu_ten(k):
                w = _cat.get(k) or u""
                p = 0
                if u"一人" in w:
                    p -= 2                  # 顔がはっきり分かるもの
                if u"アップ" in w:
                    p -= 1
                if any(x in w for x in (u"使用不可", u"実写", u"文字あり")):
                    p += 50                 # 出してはいけない絵は最後
                return (p, natkey(k))
            _kou.sort(key=_aisatsu_ten)
            _n, _j = 0, 0
            _pinned = []        # 押さえた所（採点に渡す）
            for _i in range(len(rows)):
                _du, _im, _tx = rows[_i]
                if not any(x in (_tx or u"") for x in AISATSU):
                    continue
                if _hito in (_cat.get(_im) or u""):
                    continue                # もう当たっている
                rows[_i] = (_du, _kou[_j % len(_kou)], _tx)
                _pinned.append(_i)
                _j += 1
                _n += 1
            say(u"挨拶の字幕は %s の絵にします（差し替えより後で押さえます）%s"
                % (_hito, u"／%d枚を当て直しました" % _n if _n
                   else u"／すでに当たっていました"))
            # ■ **押さえた所を採点にも渡す**（2026-10-29・本人の採点 [002]）
            #
            #     [002] どうもこんにちは、かさです。
            #           絵の中: 一人 ロキシー 青髪 長い髪 少年少女 アップ
            #           → 話数ちがい（この章は Ⅲ第11話/第12話/第5話/第14話 の話）
            #
            # ここは本人の「必ずロキシー」をこちらが押さえた所で、
            # **話数はわざと見ていない**（挨拶はチャンネルの顔で、
            # どの話数の絵でもよい）。ところが採点には何も渡していないので、
            # **重さ6の「ひどい」として数えられていた。**
            # 差し替えのときと同じ形で渡す（判断を2か所に書かない）。
            # ここは番号で書かないので、採点には**押さえた番号**を渡す。
            try:
                _gyaku = {}
                for _no3, _i3 in (ban or {}).items():
                    _gyaku[_i3] = _no3
                _pin = sorted(_gyaku[_i4] for _i4 in _pinned if _i4 in _gyaku)
                # **_使った差し替え.txt には足さない。** 採点はそちらを
                # 差し替え.txt と**かけ算**している（当てていない指定を
                # 本人のものと見ないため）。挨拶は差し替え.txt に無いので、
                # 足しても消える。別のファイルで渡す。
                io.open(os.path.join(HERE, OSAETA), "w",
                        encoding="utf-8-sig", newline="\r\n").write(
                        u"\r\n".join(
                            [u"# こちらが**必ず**と決めて押さえた絵の番号。",
                             u"# いまは挨拶（必ず %s）だけです。" % _hito,
                             u"# 採点(miru_kekka.py)はこれを見て、"
                             u"話数ちがい・人ちがいで責めません。",
                             u"# 自動で作り直されるので、手で直す必要はありません。"]
                            + [u"%d" % x for x in _pin]) + u"\r\n")
                if _pin:
                    say(u"  挨拶の %s番 は採点にも「押さえた絵」として渡します"
                        u"（話数はわざと見ていないので、責めさせない）"
                        % u"・".join(u"%d" % x for x in _pin))
            except Exception:
                pass

    # --- 画像を出力サイズにそろえる(同じ絵は1回だけ) ---
    work = os.path.join(HERE, SONOTA_DIR, "_work")
    norm = os.path.join(work, "norm")
    if not os.path.isdir(norm):
        os.makedirs(norm)
    uniq = []
    for (_, img, _t) in rows:
        if img not in uniq:
            uniq.append(img)

    # ■ 作り始めたあとで消えた絵は、同じフォルダの別の絵に替える（2026-11-17・本人のログ）
    #
    #   本人の v195 は「画像が見つかりません: …\かぐや様は告らせたい\166_xef5ee808caa6_x2.png」
    #   で止まった。この名前は、動画を作り始めたときに数えた絵の一覧に**あった**
    #   （割り当ては数えた絵からしか選ばない）。絵をそろえる時点で無くなっていた ──
    #   作っている間にフォルダの絵が消された（入れ替えた）と見るのが筋。
    #   前の回の割り当て表を使い回したときも、消した絵の名前が残る。
    #   1枚のために動画をまるごと止めない。同じフォルダの、まだ使っていない絵に替えて知らせる。
    def _aru(k):
        if k == MUJI:
            return True
        src0 = k if os.path.isabs(k) else imgpath.get(k, os.path.join(a.images, k))
        return os.path.exists(src0)
    kieta = [k for k in uniq if not _aru(k)]
    if kieta:
        kawari = {}
        ima = set(uniq)
        for k in kieta:
            fol0 = k.rsplit(u"/", 1)[0] if u"/" in k else u""
            kouho0 = [x for x in images
                      if fol0 and x.rsplit(u"/", 1)[0] == fol0 and x not in ima
                      and x not in kawari.values() and not wa_koushiki(x) and _aru(x)]
            if not kouho0:
                kouho0 = [x for x in images
                          if fol0 and x.rsplit(u"/", 1)[0] == fol0 and x != k and _aru(x)]
            if kouho0:
                kawari[k] = barakeru(sorted(kouho0, key=natkey))[0]
            elif OSUSUME[0]:
                kawari[k] = MUJI          # そのフォルダに1枚も残っていない。別の作品の絵は出さない
            else:
                die(u"画像が見つかりません: " + k + u"  (割り当て表の名前を確認してください)")
        rows = [(du0, kawari.get(img0, img0), tx0) for (du0, img0, tx0) in rows]
        uniq = []
        for (_, img, _t) in rows:
            if img not in uniq:
                uniq.append(img)
        say(u"⚠ 動画を作り始めたあとで無くなった絵が %d枚ありました。同じ作品の別の絵に替えています"
            u"（作っている間は、画像フォルダの絵を消したり入れ替えたりしないでください）:" % len(kieta))
        for k in kieta[:8]:
            say(u"    %s → %s" % (k, kawari[k]))
    say(u"画像を %dx%d にそろえています (%d枚)…" % (w, h, len(uniq)))
    cache = {}
    # 絵を横に動かすときは、あらかじめ大きめにそろえておく。
    # 断片を作るときに、その大きいほうから画面ぶんを切り出して動かす。
    ugokasu = unicode_bool(mi.get(u"画像を動かす", u"はい"))
    kakudai = max(1.0, min(1.5, float(mi.get(u"画像の拡大", 1.10))))
    nw, nh = w, h
    if ugokasu:
        nw = int(round(w * kakudai)); nw -= nw % 2
        nh = int(round(h * kakudai)); nh -= nh % 2
    if MUJI in uniq:
        # 作品のフォルダが無い章がある。無地の絵をここで作る（章タイトルと同じ色）
        if not muji_tsukuru(w, h, en.get("card_iro")):
            die(u"無地の絵（その他/無地.png）を作れませんでした。ffmpeg を確かめてください。")
    soroe = []          # まだそろえていない絵（そろえた絵は その他/_work/norm に残り、次の回は読むだけ）
    for img in uniq:
        src = img if os.path.isabs(img) else imgpath.get(img, os.path.join(a.images, img))
        if not os.path.exists(src):
            die(u"画像が見つかりません: " + src + u"  (割り当て表の名前を確認してください)")
        key = u"%s|%d|%d|%dx%d|%s" % (os.path.abspath(src), os.path.getsize(src),
                                      int(os.path.getmtime(src)), nw, nh, a.fit)
        dst = os.path.join(norm, hashlib.md5(key.encode("utf-8")).hexdigest()[:16] + ".png")
        if not os.path.exists(dst) and dst not in [x[1] for x in soroe]:
            soroe.append((src, dst))
        cache[img] = dst
    # 1枚ずつは独立した仕事なので、断片づくりと同じく並べて走らせる（2026-11-20・本人「時間がかかりすぎる」。
    # 本人の回と同じ大きさで 224枚を1枚ずつ順番に 65秒かかっていた）。1枚ごとの中身は前と同じ
    if soroe:
        t_so = time.time()
        nin_so = a.jobs if a.jobs > 0 else max(2, min(8, int((os.cpu_count() or 2) * 1.5)))
        if nin_so <= 1 or len(soroe) == 1:
            for (src, dst) in soroe:
                normalize(src, dst, nw, nh, a.fit)
        else:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=nin_so) as ex:
                list(ex.map(lambda sd: normalize(sd[0], sd[1], nw, nh, a.fit), soroe))
        say(u"  そろえた絵 %d枚（%d個ずつ並べて %.1f秒）" % (len(soroe), nin_so, time.time() - t_so))

    # --- 章タイトルのカードを、章の頭にはさむ ---
    # 1.5秒ぶん尺が増えるので、あとで音声にも同じだけ無音を入れる。
    # 入れないと、ここから先がまるごとずれる。
    cards = {}          # 新しい並びでの位置 -> 章の名前
    # 場所は差し替えの前に求めてある（番号を合わせるため）。同じものを使う。
    card_moto = list(kaado)
    if card_moto:
        # 章ごとに、カードに向いた絵をその章の中から選び直す
        cat_for_card = load_catalog(a.catalog, images) \
            if (os.path.exists(a.catalog) and not OSUSUME[0]) else {}
        kugiri = [x[0] for x in card_moto] + [len(rows)]
        card_moto = [(ii, card_no_e(rows, ii, kugiri[n + 1], ti, cat_for_card), ti)
                     for n, (ii, ti) in enumerate(card_moto)]
        cdir = os.path.join(HERE, SONOTA_DIR, "card")
        if not os.path.isdir(cdir):
            os.makedirs(cdir)
        byou = en["card_byou"]
        atarashii, zure = [], 0
        ci, nuketa = 0, 0
        te2 = set()
        for i, row in enumerate(rows):
            while ci < len(card_moto) and card_moto[ci][0] == i:
                _, moto, title = card_moto[ci]
                key = u"@@card%02d" % ci
                png = os.path.join(cdir, "card%02d.png" % ci)
                # 公式画像は丸ごと見せるもの。背景を抜くと絵が壊れます。
                nuki = en.get("card_nuki", True) and not wa_koushiki(moto)
                _, ok = make_card(cache[moto], png, w, h,
                                  en["card_iro"], en["card_hidari"],
                                  nuki=nuki)
                if ok:
                    nuketa += 1
                cache[key] = png
                cards[len(atarashii)] = title
                atarashii.append((byou, key, u""))
                ci += 1
            if i in TE_IDX:
                te2.add(len(atarashii))     # カードを入れると番号がずれるので付けかえる
            atarashii.append(row)
        rows = atarashii
        TE_IDX.clear()
        TE_IDX.update(te2)
        say(u"章タイトルのカードを %d枚 はさみました (1枚 %.1f秒)"
            % (len(cards), byou))
        say(u"  うち %d枚は背景を消してキャラだけにしました（残り %d枚は"
            u"抜けなかったので絵のまま）" % (nuketa, len(cards) - nuketa))

    # --- 作品の頭の1文を「題字の画面」にする（本人の指定・2026-11-15）---
    #
    #   ③「最初の作品は」等の作品が切り替わるシーンは、エフェクトで切り替える
    #   ④ タイトルと制作会社を説明するところの字幕は、添付（暗殺教室の画面）の配置
    #
    # はじめは「左に公式画像・右に題名」のカードに組んで見せたら、本人から
    #
    #   > 右半分の文字は必要なく、各アニメの画像の1と名前のついた画像を
    #   > そのまま貼るだけで、この時の字幕は中央下側のものを採用し、
    #   > 右側のものは消してください
    #
    # だから**公式画像をそのまま全面に出す。** 組まない・切り抜かない・右に字を置かない。
    # 字幕は下の帯（制作：○○／作品名）だけ。右上の章の名前もこのあいだは出さない。
    #
    # 前は声の無い1.5秒の章カードをはさんでから、題名の文をふつうの字幕で出していた。
    # いまは**題名と制作を言う1文そのもの**がこの画面。尺は伸びない。
    # 入るときのエフェクトは 演出.txt の「区切り 章」（ページめくり）。
    daiji = []
    if DAIJI[0] and chaps0:
        kou_nashi = []
        for (s0, e0, title, sakuhin, seisaku) in daiji_basho(rows, chaps0):
            moto = None
            # 本人が入れ替え表（差し替え.txt）でこの文の絵を選んでいたら、それが先
            te3 = [rows[j][1] for j in range(s0, e0 + 1)
                   if j in TE_IDX and not rows[j][1].startswith(u"@@")]
            if te3:
                moto = max(set(te3), key=te3.count)
            for j in range(s0, e0 + 1):
                if moto:
                    break
                if wa_koushiki(rows[j][1]):
                    moto = rows[j][1]
                    break
            if moto is None:
                # 公式画像が無い作品。その文のすぐあとに出る絵（その作品の絵）を出す
                kou_nashi.append(sakuhin)
                for j in list(range(e0 + 1, min(len(rows), e0 + 4))) + [e0]:
                    if not rows[j][1].startswith(u"@@"):
                        moto = rows[j][1]
                        break
            if not moto or moto not in cache:
                continue
            # 文のあいだは1枚の絵（「続いての作品は、」だけ別の絵、にしない）
            for j in range(s0, e0 + 1):
                rows[j] = (rows[j][0], moto, rows[j][2])
            daiji.append((s0, e0, title, sakuhin, seisaku))
        if daiji:
            say(u"作品の頭の1文 %d か所を「題字の画面」にしました"
                u"（公式画像をそのまま全面に・下の帯に 制作 と 作品名）" % len(daiji))
        for nm in kou_nashi:
            say(u"  ! %s は公式画像（1.jpg など）が無いので、その作品のほかの絵を出しています" % nm)

    # ■ 作品の頭の1文の公式画像（「1」）は、動かさず、画面の大きさに合わせる（2026-11-22・本人の指定）
    #
    #   > おすすめアニメ紹介における最初部分、つまり画像「1」のものを使う部分だけは、画像は動かさず、
    #   > 拡大も画面サイズに合わせたものにしてください。
    #
    #   ほかの絵は動かすために 1.10倍（見た目.txt「画像の拡大」）で揃えて切り出している。公式画像だけは
    #   画面ちょうど（1.0倍）で揃えた絵を別に作り（揃え方は同じ blur）、向きを付けない（動かない）。
    #   となりの断片の切り替えエフェクトでも、前の絵としてこちらを使う（切り替えで大きさが跳ねない）
    seishi_e = {}           # 行の番号 → 画面ちょうどに揃えた公式画像
    if daiji and ugokasu and (nw, nh) != (w, h):
        _sz = {}
        for (s0, e0, _t, _s, _p) in daiji:
            moto = rows[s0][1]
            if not wa_koushiki(moto):
                continue
            if moto not in _sz:
                src = moto if os.path.isabs(moto) else imgpath.get(moto, os.path.join(a.images, moto))
                key = u"%s|%d|%d|%dx%d|%s|seishi" % (os.path.abspath(src), os.path.getsize(src),
                                                     int(os.path.getmtime(src)), w, h, a.fit)
                dst = os.path.join(norm, hashlib.md5(key.encode("utf-8")).hexdigest()[:16] + ".png")
                if not os.path.exists(dst):
                    normalize(src, dst, w, h, a.fit)
                _sz[moto] = dst
            for j in range(s0, e0 + 1):
                seishi_e[j] = _sz[moto]
        if seishi_e:
            say(u"  作品の頭の公式画像 %d枚は、動かさずに画面の大きさに合わせて映します" % len(_sz))

    # --- 切り替わりをフレームにそろえる(絵と字幕を1フレームも狂わせない) ---
    fps = a.fps
    ends, cum = [], 0.0
    for (du, _img, _t) in rows:
        cum += du
        ends.append(int(round(cum * fps)) / float(fps))
    for i in range(1, len(ends)):                 # 最低1フレームは確保する
        if ends[i] <= ends[i - 1]:
            ends[i] = ends[i - 1] + 1.0 / fps
    starts = [0.0] + ends[:-1]

    # --- 字幕(ASS) ---
    total = ends[-1]
    font = a.font or mi[u"フォント"]
    size = a.sub_size or max(24, int(round(min(w, h)
                                          / max(6.0, mi[u"字幕の大きさ"]))))
    sub_chars = a.sub_chars or int(mi[u"字幕の1行"])
    sub_lines = a.sub_lines or max(1, int(mi[u"字幕の行数"]))
    credit, chaps = u"", []
    ov_aru = os.path.exists(a.overlay)
    if ov_aru:
        credit, chaps = load_overlay(a.overlay)
    if a.credit is not None:
        credit = a.credit

    # 字幕は割り当て表からそのまま作るので、絵の切り替わりと必ず一致する
    cues = []
    for i, (_du, _img, tx) in enumerate(rows):
        if tx.strip():
            cues.append((starts[i], ends[i], tx.strip()))

    ass = None
    if not a.no_sub:
        if not cues:
            say(u"割り当て表にセリフが入っていないので、字幕は焼き込みません。")
        else:
            spans = chapter_spans(cues, chaps, total) if chaps else []
            # 5列目があれば、章の区間ごとに引用元を出し分ける。
            # 空の章は、上の 引用 の行（credit）に戻る。
            if ov_aru and spans and a.credit is None:
                shou_c = load_shou_credit(a.overlay)
                if any(shou_c):
                    credit = [(st, en,
                               (shou_c[i] if i < len(shou_c) and shou_c[i]
                                else credit))
                              for i, (st, en, _t) in enumerate(spans)]
            # ■ 左上は**いま出ている絵の作品**の ©（本人の指定・2026-11-15）
            #   著作権.txt に作品フォルダごとの表記がある。無い作品は、
            #   今までどおり章の5列目 → 引用 の行に戻る（調べていない © は書かない）。
            chosaku = load_chosaku(os.path.join(HERE, u"著作権.txt")) \
                if a.credit is None else {}
            if chosaku:
                def moto_credit(t):
                    if isinstance(credit, (list, tuple)):
                        for (c0, c1, ctx) in credit:
                            if c0 <= t < c1:
                                return ctx
                        return u""
                    return credit or u""
                ev, atatta, nashi_fol = [], 0, set()
                # ■ 絵から引けないとき（無地・章カード）は、その章の作品で引く
                #   （2026-11-16・本人「ISの作品紹介では、左上が参照元に代わっていない」）
                #   IS はフォルダが無く無地なので、絵からは作品が分からなかった。
                shou_e = shou_no_wasuu(rows, chaps) if chaps else [u""] * len(rows)
                for i, (_du, img, _tx) in enumerate(rows):
                    fol = e_no(img)
                    ctx = chosaku_hiku(chosaku, fol) \
                        if (fol and fol != MUJI.split(u"/")[0]) else u""
                    if not ctx and (img == MUJI or img.startswith(u"@@")) \
                            and shou_e[i] and u" / " not in shou_e[i]:
                        ctx = chosaku_hiku(chosaku, shou_e[i])
                    if ctx:
                        atatta += 1
                    else:
                        if fol and fol != MUJI.split(u"/")[0]:
                            nashi_fol.add(fol)
                        ctx = moto_credit(starts[i])
                    if ev and ev[-1][2] == ctx and abs(ev[-1][1] - starts[i]) < 0.01:
                        ev[-1] = (ev[-1][0], ends[i], ctx)
                    else:
                        ev.append((starts[i], ends[i], ctx))
                credit = ev
                say(u"  左上の引用: 絵の作品に合わせて出します（%d枚が 著作権.txt に当たり・"
                    u"切り替わり %d 回）" % (atatta, len(ev)))
                for f3 in sorted(nashi_fol)[:12]:
                    say(u"    ! %s の ©表記が 著作権.txt にありません（共通の表記を出しています）" % f3)
            ass = os.path.join(work, "burn.ass")
            card_ev = [(starts[i], ends[i], cards[i]) for i in sorted(cards)]
            daiji_ev = [(starts[s0], ends[e0], seisaku, sakuhin)
                        for (s0, e0, _t, sakuhin, seisaku) in daiji]
            n = write_ass(cues, ass, w, h, font, size, sub_chars, sub_lines,
                          credit=credit, chapters=spans, total=total,
                          safe_bottom=a.safe_bottom, hook_until=a.hook_sec,
                          mi=mi, cards=card_ev, hidari=en["card_hidari"],
                          daiji=daiji_ev, daiji_iro=en.get("daiji_iro", u"FFF36B"))
            dup = sum(1 for i in range(1, len(cues))
                      if cues[i][2] == cues[i - 1][2])
            say(u"字幕を焼き込みます (%d枚 / %s %dpx / 画像1枚につき字幕1つ)"
                % (n, font, size))
            longest = max(len(c[2]) for c in cues)
            say(u"  いちばん長いセリフ %d文字 / 同じ字幕の連続 %d箇所" % (longest, dup))
            if credit and not isinstance(credit, (list, tuple)):
                say(u"  左上の引用: " + credit)
            if spans:
                say(u"  右上のチャプター: %d本" % len(spans))
                for (st, _en, t) in spans:
                    say(u"    %s  %s" % (mmss(st), t.replace(u"\\N", u" / ")))
            hookae = len(chaps) - len(spans)
            if chaps and hookae:
                say(u"  台本に見つからなかったチャプターのキーワード %d本:" % hookae)
                atta = set(t for (_s, _e, t) in spans)
                for (key, title, _eps) in chaps:
                    if title not in atta:
                        say(u"    × %-16s → %s" % (key, title.replace(u"\\N", u" / ")))
            TARINAI.extend(kakete_iru(a, mi_aru, ov_aru, credit, chaps, spans))
            TARINAI.extend(font_shirabe(font))

    # --- プレビュー(1枚だけ) ---
    if a.preview is not None:
        if not ass:
            die(u"字幕が無いのでプレビューできません。")
        if a.preview < 0:
            cue = max(cues, key=lambda c: len(c[2]))
            say(u"いちばん長いセリフでプレビューします。")
        else:
            cue = min(cues, key=lambda c: abs(c[0] - a.preview))
        img = rows[0][1]
        for i, (_du, im, _t) in enumerate(rows):
            if ends[i] > cue[0]:
                img = im
                break
        one = os.path.join(work, "preview.ass")
        sp = chapter_spans(cues, chaps, total) if chaps else []
        here_title = [t for (st, en, t) in sp if st <= cue[0] < en]
        write_ass([(0.0, 5.0, cue[2])], one, w, h, font, size,
                  sub_chars, sub_lines, credit=credit,
                  chapters=[(0.0, 5.0, here_title[0])] if here_title else [],
                  total=5.0, mi=mi)
        out = os.path.join(SONOTA_DIR, u"プレビュー.png")
        run([need("ffmpeg"), "-y", "-loglevel", "error", "-i", cache[img],
             "-vf", "subtitles=" + ass_path(one), "-frames:v", "1", out])
        say(u"")
        say(u"プレビューを作りました: " + os.path.join(HERE, out))
        say(u"  セリフ: " + cue[2][:40])
        say(u"  文字を大きくするなら  --sub-size 58 、1行を短くするなら  --sub-chars 22")
        return

    # --- 書き出し ---
    # fps=... を先に通すこと。concatの出力は1枚につき1フレームしかないので、
    # 先に subtitles を置くと「絵1枚につき字幕1枚」が固定されてズレる。
    # silent.mp4 は 1枚=Nフレームで作った固定フレームレートの動画なので、
    # subtitles は毎フレーム正しく評価される。
    vf = ("subtitles=" + ass_path(ass) + ",format=yuv420p") if ass \
         else "format=yuv420p"
    # --- 1枚ずつ「ちょうどNフレーム」の断片にして、それを連結する ---
    # concatデマルチプレクサに秒で尺を渡すと、入力の時間単位に丸められて
    # 後半ほどズレる。フレーム数で作れば1フレームも狂わない。
    segdir = os.path.join(work, "seg")
    if not os.path.isdir(segdir):
        os.makedirs(segdir)
    frames = [int(round((ends[i] - starts[i]) * fps)) for i in range(len(rows))]
    frames = [max(1, n) for n in frames]

    # 演出(区切りの種類ごとのエフェクトと効果音)
    kinds = kimeru_basho(rows, starts, chaps, en) if en["kubun"] else {}
    # カードそのものが章の切れ目なので、カードに演出を付け、
    # カードの直後の絵には付けない（2回続けて鳴るのを防ぐ）
    for ci in sorted(cards):
        kinds[ci] = u"章カード"
        kinds.pop(ci + 1, None)
    if cards:
        en["kubun"][u"章カード"] = {"se": en["card_se"], "fx": en["card_fx"],
                                    "dur": min(0.6, en["card_byou"] * 0.4)}
    if a.no_fx:
        kinds = {}

    segcache, seglist = {}, []
    say(u"断片を作っています (%d本)…" % len(rows))
    if kinds:
        tally = {}
        for k in kinds.values():
            tally[k] = tally.get(k, 0) + 1
        say(u"  演出: " + u" / ".join(
            u"%s %d か所(%s)" % (k, tally[k], en["kubun"].get(k, {}).get("fx", u"-"))
            for k in sorted(tally, key=lambda x: -tally[x])))

    # --- 絵を横に動かす速さを決める ---
    #
    # いちばん長く映る絵でも右端を越えない速さにし、それを全部の絵で使う。
    # 章カードは動かさない（左右で絵と文字を分けているので、動くと崩れる）。
    kyori, hayasa, yoko, tate = 0, 0.0, 0, 0
    grp_s, grp_hy = {}, {}      # かたまりごとの拡大と速さ（長く映る絵だけ）
    muki, keika = {}, {}
    if ugokasu:
        # ■ 同じ絵が続く所は、ひと続きの動きにする
        #   （2026-10-13・本人「同じ画像を字幕を跨いで使う場合、
        #     字幕ごとに画像の動きをやり直すのは違和感がある」）
        #
        # 動きは crop の x に `min(距離, 速さ*t)` を入れて出しているが、
        # **t は断片ごとに 0 から始まる。** だから同じ絵が2枚3枚続くと、
        # 字幕が変わるたびに絵が元の位置へ戻って、また動き出していた。
        #
        # 直し: 同じ絵が続くひと続き（ひとかたまり）を見つけて、
        #   ・向きは**かたまりに1つ**
        #   ・経過は**かたまりの頭から**数える（keika[i] を足す）
        # こうすると、最初の字幕から最後の字幕まで一定の速さで流れる。
        kumi = []            # [(頭の添字, [添字...])]
        for i in range(len(rows)):
            if rows[i][1].startswith(u"@@") or rows[i][1] == MUJI:
                kumi.append(None)        # 章カード・無地で必ず切れる（無地は動かさない）
                continue
            if kumi and kumi[-1] is not None \
                    and rows[kumi[-1][-1]][1] == rows[i][1]:
                kumi[-1].append(i)
            else:
                kumi.append([i])
        hitotsuzuki = [k for k in kumi if k]
        # 速さは「いちばん長いひと続き」で使い切る形にする。
        # 1枚ずつで決めると、続いた所で途中で端に当たって止まってしまう。
        nagai = max((sum(frames[j] for j in k) / float(fps))
                    for k in hitotsuzuki) if hitotsuzuki else 0.0
        # ■ 速さの基準は「いちばん長い絵」ではなく、上限で切る（2026-11-16・本人の指定）
        #
        #   > 画像をもう少し動かしてください。今のままでは動きが小さすぎます。
        #
        #   本人のラブコメ20選は「いちばん長い 49.93秒 で使い切る速さ（毎秒 1.6px）」
        #   ＝ 2秒の絵で 3px しか動いていなかった。49.9秒は**作品のフォルダが無い章の
        #   無地の絵**（13枚つづき）で、その1か所に全部の絵の速さが引きずられていた。
        #   無地は動かさないことにし、基準の尺も 見た目.txt の「動きの基準の秒数」で切る。
        #   それより長く映る絵は、その秒数で端まで動いて止まる。
        nagai_moto = nagai
        try:
            _kj = float(mi.get(u"動きの基準の秒数", 4.0))
        except Exception:
            _kj = 4.0
        if _kj > 0:
            nagai = min(nagai, _kj)
        bai = max(0.05, min(1.0, float(mi.get(u"動きの速さ", 0.75))))
        kyori, hayasa, yoko, tate = pan_kesan(w, h, kakudai, nagai, bai)
        # ■ 長く映る絵も、映っている間ずっと動かす（2026-11-18・本人の指定）
        #
        #   > 画像の動かし方ですが、しっかり最初から最後まで動かすようにしてください。
        #   > 動かす速さは今ぐらいがちょうどいいので、動きが途中で終わってしまうものに
        #   > 関しては、もう少し画像の拡大具合を調整するなどを行って調整してください。
        #
        #   速さは「動きの基準の秒数」（4秒）で決めた 毎秒約20px のまま。動ける幅は
        #   1.1倍の縦の余り 108px なので、約5秒より長く映る絵は途中で端に着いて止まっていた。
        #   かたまり（同じ絵が続く所）ごとに、映る長さ×速さ ぶんの余りが出るまで拡大を上げる。
        #   上げすぎると絵が粗くなるので、全体の拡大は「動きの拡大の上限」（1.45倍）まで。
        #   それでも足りない長い絵だけ、その絵の速さを落として、終わりにちょうど端へ着かせる。
        grp_s, grp_hy = {}, {}
        nobashi, osoku, s_max = 0, 0, 1.0
        if kyori:
            try:
                _jog = float(mi.get(u"動きの拡大の上限", 1.45))
            except Exception:
                _jog = 1.45
            jogen = max(kakudai, min(1.8, _jog))
            for k in hitotsuzuki:
                dur_k = sum(frames[j] for j in k) / float(fps)
                D = hayasa * dur_k + 2.0
                if D <= kyori:
                    continue
                s_k = (h + D) / float(nh)
                hy_k = hayasa
                if s_k * nh / float(h) > jogen:
                    s_k = jogen * h / float(nh)
                    W2 = int(round(nw * s_k)); W2 -= W2 % 2
                    H2 = int(round(nh * s_k)); H2 -= H2 % 2
                    hy_k = max(1.0, min(W2 - w, H2 - h) - 2.0) / max(0.1, dur_k)
                    osoku += 1
                for j in k:
                    grp_s[j], grp_hy[j] = s_k, hy_k
                nobashi += 1
                s_max = max(s_max, s_k * nh / float(h))
        if kyori:
            mae = None
            for k in hitotsuzuki:
                mae = pan_muki(k[0], mae)      # 向きはかたまりに1つ
                t0 = 0.0
                for j in k:
                    muki[j] = mae
                    keika[j] = t0              # かたまりの頭からの経過
                    t0 += frames[j] / float(fps)
            kazu = {}
            for m in muki.values():
                kazu[m] = kazu.get(m, 0) + 1
            say(u"絵を動かします: %.2f倍に広げ、余り 横%dpx 縦%dpx。"
                u"小さいほうの %dpx を全方向の距離にそろえます" % (kakudai, yoko, tate, kyori))
            say(u"  %.2f秒 で使い切る速さの %.2f倍（毎秒 %.1fpx）/ "
                u"2秒の絵なら %.0fpx（画面の %.1f%%）%s"
                % (nagai, bai, hayasa, min(kyori, hayasa * 2),
                   100.0 * min(kyori, hayasa * 2) / w,
                   (u"（いちばん長い絵は %.1f秒。それより長い絵は端で止まります）"
                    % nagai_moto) if nagai_moto > nagai + 0.01 else u""))
            if nobashi:
                say(u"  長く映る絵 %d か所は、映っている間ずっと動くように拡大を上げました"
                    u"（いちばん大きいもの %.2f倍）%s"
                    % (nobashi, s_max, (u"。うち %d か所は上限 %.2f倍 に届いたので、"
                                        u"その絵だけ少しゆっくり動かします" % (osoku, jogen))
                       if osoku else u""))
            _K = max(1, min(4, int(round(float(mi.get(u"動きの細かさ", 3.0))))))
            say(u"  動きの細かさ: 動く向きだけ %d倍に広げて切り、縮めます"
                u"（刻みが 1/%d。%.2fpx/コマ → %.2fpx/コマ相当）"
                % (_K, _K, hayasa / 30.0, hayasa * _K / 30.0)
                if _K > 1 else u"  動きの細かさ: 1倍（整数の刻み。段がつきます）")
            say(u"  方向はバラバラ（直前とはちがう向き）: "
                + u" / ".join(u"%s %d枚" % (m, kazu.get(m, 0)) for m in PAN_MUKI))
            tsuzuki = [k for k in hitotsuzuki if len(k) > 1]
            if tsuzuki:
                say(u"  同じ絵が続く %d か所は、ひと続きの動きにしました"
                    u"（いちばん長いもの %d枚つづき・%.1f秒）"
                    % (len(tsuzuki), max(len(k) for k in tsuzuki),
                       max(sum(frames[j] for j in k) / float(fps)
                           for k in tsuzuki)))
        else:
            ugokasu = False

    # ■ 絵は1回だけ読み、決まった拡大も1回だけする（2026-11-20・本人「時間がかかりすぎる」）
    #
    #   前は「-loop 1」で絵を入れていたので、**1コマごとに PNG（2112×1188）を読み直し**、
    #   滑らかに動かすための「動く向きだけ3倍に広げる」拡大（6336×1188）も**1コマごとにやり直していた**。
    #   本人の回と同じ長さ（19分・3万4千コマ）で断片づくりが 1064.7秒＝全体のほとんど。
    #   いまは絵を1枚として読み、決まった拡大のあとで同じコマを繰り返す（loop）。時刻は
    #   setpts=N/(fps*TB) で前と同じ n/fps にするので、切り出す位置（t の式）も、出来るコマも前と同じ。
    kuri = u"loop=loop=-1:size=1:start=0,setpts=N/(%d*TB)" % fps

    def pan_chain(label_in, label_out, m, zure=0.0, s_k=1.0, hy_k=None):
        u"""大きい絵から画面ぶんを切り出す。m が向き（None なら動かさない）。

        crop の x / y に t を入れると1コマずつ計算し直してくれる。
        min / max で止めてあるので、どの向きでも端を越えない。
        動く帯は余りの**まん中**に置くので、絵の中心から大きく外れない。
        """
        # ■ 動きの細かさ（2026-10-19・本人の指定「すこし角ついている」）
        #
        # crop の x は **整数に切り捨てられる。**
        # 今回の本人の動画は 7.5px/秒 ＝ 0.25px/コマ だったので、
        # **4コマに1回だけ 1px 跳ぶ。** これが「角」。
        # （前回は最長4秒で 20.2px/秒＝0.67px/コマ。今回 10.73秒の
        #   ひと続きがあるため遅くなり、段つきが目に見えるようになった）
        #
        # 直し: いったん K倍に広げて切り、そのあと縮める。
        # 大きい側では 0.25×K px/コマ 動くので、刻みが 1/K になる。
        #
        # 細かい模様の絵で、コマ間の変化のばらつき（＝段つき）を実測:
        #     K=1（いま） 平均14.39 / **ばらつき23.45**
        #     K=2        平均13.18 / ばらつき13.23
        #     K=3        平均13.36 / **ばらつき 8.28**  ← これにした
        # zoompan も試したが、時間の変数が t でなく on で、
        # こちらも整数で、しかもコマ数が狂うので使わない。
        K = max(1, min(4, int(round(float(mi.get(u"動きの細かさ", 3.0))))))
        # かたまりごとの拡大（長く映る絵だけ 1 より大きい）。上の注記を読むこと
        pre = u""
        yoko_, tate_, kyori_ = yoko, tate, kyori
        hayasa_ = hayasa if hy_k is None else hy_k
        if m and s_k > 1.0005:
            W2 = int(round(nw * s_k)); W2 -= W2 % 2
            H2 = int(round(nh * s_k)); H2 -= H2 % 2
            pre = u"scale=%d:%d:flags=bicubic," % (W2, H2)
            yoko_, tate_ = W2 - w, H2 - h
            kyori_ = min(yoko_, tate_)
        x0 = (yoko_ - kyori_) / 2.0          # 横に動く帯の左端
        y0 = (tate_ - kyori_) / 2.0          # 縦に動く帯の上端
        # zure … そのかたまりの頭からの経過。同じ絵が続く所をつなぐ。
        susumu = u"min(%d,%.4f*(t+%.3f))" % (kyori_, hayasa_, max(0.0, zure))
        if m == u"左へ":        # 絵が左へ流れる＝切り出しが右へ進む
            x, y = u"'%.1f+%s'" % (x0, susumu), u"%.1f" % (tate_ / 2.0)
        elif m == u"右へ":
            x, y = u"'%.1f-%s'" % (x0 + kyori_, susumu), u"%.1f" % (tate_ / 2.0)
        elif m == u"上へ":
            x, y = u"%.1f" % (yoko_ / 2.0), u"'%.1f+%s'" % (y0, susumu)
        elif m == u"下へ":
            x, y = u"%.1f" % (yoko_ / 2.0), u"'%.1f-%s'" % (y0 + kyori_, susumu)
        else:
            x, y = u"(iw-%d)/2" % w, u"(ih-%d)/2" % h
            return u"[%s]crop=%d:%d:x=%s:y=%s,%s[%s];" \
                % (label_in, w, h, x, y, kuri, label_out)
        if K <= 1:
            return u"[%s]%s%s,crop=%d:%d:x=%s:y=%s[%s];" \
                % (label_in, pre, kuri, w, h, x, y, label_out)
        # ■ **広げるのは「動く向きだけ」。** 縦横とも広げる必要はない。
        #
        # 動きは横か縦のどちらか一方なので、その向きだけ K倍にすれば
        # 刻みは同じだけ細かくなる。画素は K倍で済み、K×K倍にならない。
        # 実測（10秒の絵・段つきはコマ間の変化のばらつき）:
        #
        #                     段つき   書き出し時間
        #   いま（K=1）        23.45      1.00倍
        #   縦横とも3倍         8.28      **5.70倍**
        #   動く向きだけ3倍     7.98      **1.03倍**  ← これにした
        #   動く向きだけ4倍     7.87      1.06倍（これ以上細かくしても変わらない）
        #
        # **同じ滑らかさが、ほぼ無料で手に入る。**
        susumuK = u"min(%d,%.4f*(t+%.3f))" % (kyori_ * K, hayasa_ * K,
                                              max(0.0, zure))
        if m in (u"左へ", u"右へ"):          # 横に動く → 横だけ広げる
            hiro = u"scale=iw*%d:ih:flags=bicubic" % K
            kir = u"%d:%d" % (w * K, h)
            yK = u"%.1f" % (tate_ / 2.0)
            xK = (u"'%.1f+%s'" % (x0 * K, susumuK) if m == u"左へ"
                  else u"'%.1f-%s'" % ((x0 + kyori_) * K, susumuK))
        else:                                 # 縦に動く → 縦だけ広げる
            hiro = u"scale=iw:ih*%d:flags=bicubic" % K
            kir = u"%d:%d" % (w, h * K)
            xK = u"%.1f" % (yoko_ / 2.0)
            yK = (u"'%.1f+%s'" % (y0 * K, susumuK) if m == u"上へ"
                  else u"'%.1f-%s'" % ((y0 + kyori_) * K, susumuK))
        return (u"[%s]%s%s,%s,crop=%s:x=%s:y=%s,scale=%d:%d:flags=bicubic[%s];"
                % (label_in, pre, hiro, kuri, kir, xK, yK, w, h, label_out))

    # ■ 字幕は断片を作るときに焼く（2026-11-22・本人「完了するのにおよそ一時間半…半減ぐらいにはしたい」）
    #
    #   前は「断片（ultrafast）を作る → つなぐ → 動画ぜんぶをもう一度書き出して字幕を焼く（faster）」で、
    #   **同じ動画を2回書き出していた。** 本人の回と同じ大きさで測ると 1080秒のうち 断片 260秒・最後の書き出し
    #   615秒（57%）。断片ごとに、その断片の時刻ぶん進めてから字幕を焼き（setpts で本編の時刻に合わせ、焼いたら
    #   0 に戻す）、書き出しの設定（見た目.txt の速さ・crf）で1回だけ書く。最後は つなぐ＋音を付けるだけ（コピー）。
    #   白いフラッシュ（オープニングのつなぎ）も本編の時刻で入れるので、頭の断片にそのまま入る。
    #   前の作り方は --ato-de-yaku（比べる用）
    yaki = not a.ato_de_yaku
    op_tsunagi = None
    if OSUSUME[0] and not a.no_opening:
        if opening_sagasu(a.images, a.opening)[1]:
            op_tsunagi = opening_tsunagi(mi)
    sf = [0] * len(frames)          # 断片の頭が本編の何フレーム目か
    for i in range(1, len(frames)):
        sf[i] = sf[i - 1] + frames[i - 1]
    kaki_preset = (a.preset or mi[u"書き出しの速さ"])

    def yaki_tail(i):
        u"""断片 i の最後に付ける「本編の時刻で字幕を焼く」フィルタ。"""
        t0 = sf[i] / float(fps)
        # 前の作り方と同じ順に: いったん yuv420p にしてから字幕を重ねる（前は断片を yuv420p で書いて、
        # それを読んで字幕を重ねていた。順を変えると色の変換がずれて、コマが変わる）
        f = [u"setpts=PTS+%.6f/TB" % t0, u"format=yuv420p"]
        if ass:
            f.append(u"subtitles=" + ass_path(ass))
        f.append(u"format=yuv420p")
        if op_tsunagi and t0 < op_tsunagi[1]:
            # 色つきの fade は yuv444p で出てくる。断片で形が混ざると、つないだときに読めなくなるので戻す
            f.append(u"fade=t=in:st=0:d=%.2f:color=%s,format=yuv420p" % (op_tsunagi[1], op_tsunagi[0]))
        f.append(u"setpts=PTS-STARTPTS")
        return u",".join(f)

    shigoto = []          # あとでまとめて作る断片
    for i, (_du, img, _t) in enumerate(rows):
        spec = en["kubun"].get(kinds.get(i)) if i in kinds else None
        need_mae, fil = (False, None)
        if spec:
            # 尺より長いエフェクトはかけられない
            d = min(spec["dur"], (frames[i] / float(fps)) * 0.6)
            need_mae, fil = fx_filter(spec["fx"], d)
        mae = (seishi_e.get(i - 1) or cache[rows[i - 1][1]]) if (need_mae and i > 0) else None
        if need_mae and mae is None:
            fil = None
        # 章カードは元から画面ぴったりの大きさなので、切り出しも動きもしない
        kore = muki.get(i) if (ugokasu and i not in seishi_e) else None     # 作品の頭の公式画像は動かさない
        zure = keika.get(i, 0.0) if ugokasu else 0.0
        s_k, hy_k = grp_s.get(i, 1.0), grp_hy.get(i)
        if ugokasu:
            pan = pan_chain(u"0:v", u"c0", kore, zure, s_k, hy_k)
            if mae is not None:
                pan += pan_chain(u"1:v", u"c1", None)
            if fil:
                fil = pan + fil.replace(u"[0:v]", u"[c0]").replace(u"[1:v]", u"[c1]")
        # **経過も鍵に入れること。** 入れないと、同じ絵・同じ尺の断片を
        # 使い回してしまい、つないだ意味が無くなる。
        e_i = seishi_e.get(i) or cache[img]
        key = (e_i, frames[i], mae, fil, kore, round(zure, 3), round(s_k, 4),
               round(hy_k or 0.0, 3), sf[i] if yaki else None)
        seg = segcache.get(key)
        if seg is None:
            seg = os.path.join(segdir, "s%05d.mp4" % len(segcache))
            # 絵は1枚として読む（-loop 1 にしない）。繰り返すのはフィルタの中の kuri（上の注記）
            cmd = [need("ffmpeg"), "-y", "-loglevel", "error",
                   "-framerate", str(fps), "-i", e_i]
            if fil:
                if mae:
                    cmd += ["-framerate", str(fps), "-i", mae]
                if not ugokasu:
                    # 動かさないときは pan が無いので、入れたところで繰り返す
                    fil = (u"[0:v]%s[r0];" % kuri + (u"[1:v]%s[r1];" % kuri if mae else u"")
                           + fil.replace(u"[0:v]", u"[r0]").replace(u"[1:v]", u"[r1]"))
                if yaki:
                    cmd += ["-filter_complex", fil + u";[v]" + yaki_tail(i) + u"[vy]", "-map", "[vy]"]
                else:
                    cmd += ["-filter_complex", fil, "-map", "[v]"]
            elif ugokasu:
                vf1 = (pan_chain(u"0:v", u"v", kore, zure, s_k, hy_k)
                       .replace(u"[0:v]", u"").rstrip(u";").replace(u"[v]", u""))
                cmd += ["-vf", vf1 + (u"," + yaki_tail(i) if yaki else u"")]
            else:
                cmd += ["-vf", kuri + (u"," + yaki_tail(i) if yaki else u"")]
            cmd += ["-frames:v", str(frames[i])] + (["-threads", "1"] if yaki else []) + [
                    "-c:v", "libx264", "-preset", kaki_preset if yaki else a.seg_preset,
                    "-crf", str(a.crf if yaki else max(12, a.crf - 6)),
                    "-pix_fmt", "yuv420p", "-g", str(fps * 2), "-an", seg]
            shigoto.append(cmd)
            segcache[key] = seg
        seglist.append(seg)

    # ■ 音（声・章カードの無音・効果音・BGM）は、断片と関係が無いので、断片を作っている間に別の手で作る
    #   （2026-11-22・本人「半減ぐらいにはしたい」。同じ大きさで測ると、音を重ねて AAC にするだけで約80秒・
    #   そのうち AAC の書き出しが50秒。断片と並べれば待たずに済む）。字幕を断片で焼くときは AAC までここで作る
    def _oto_tsukuru():
        # 効果音と BGM を、それぞれ1本のwavにして声に重ねる。
        # amix は normalize=0 にしないと声の音量が下がってしまう。
        # duration=first なので、声の長さは1サンプルも変わらない。
        oto = a.audio
        # カードぶんの無音を、声にも入れる。
        # 入れる位置は「そのカードより前の、カード以外の尺の合計」。
        if cards:
            basho, moto_t = [], 0.0
            for i in range(len(rows)):
                if i in cards:
                    basho.append((moto_t, (ends[i] - starts[i])))
                else:
                    moto_t += ends[i] - starts[i]
            shizuka = insert_silence(a.audio, os.path.join(work, "koe_card.wav"), basho)
            if shizuka:
                oto = shizuka
                say(u"  章タイトルのぶん、声に無音を %.1f秒 入れました (%d か所)"
                    % (sum(b for _a, b in basho), len(basho)))
            else:
                say(u"  ⚠ 声に無音を入れられませんでした。カードのぶんだけずれます。")
        kasaneru = []          # 声に重ねるもの
        uchikomi, secache, sekazu = [], {}, {}
        for i, k in kinds.items():
            spec = en["kubun"].get(k)
            if not spec:
                continue
            wav, atk = se_wav_ready(spec["se"], en["sevol"], work, secache)
            if wav:
                uchikomi.append((starts[i], wav, atk))
                sekazu[spec["se"]] = sekazu.get(spec["se"], 0) + 1
        if uchikomi:
            trk = build_se_track(uchikomi, sum(frames) / float(fps),
                                 os.path.join(work, "se_track.wav"),
                                 zure=en.get("sezure", 0.0))
            if trk:
                kasaneru.append(trk)
                say(u"  効果音: " + u" / ".join(u"%s %d回" % (n, c)
                                            for n, c in sorted(sekazu.items())))

        if not a.no_bgm and (en.get("bgm") or OSUSUME[0]):
            eizou = sum(frames) / float(fps)
            koe = audio_duration(oto)
            bgm, wari_b, bdir = None, [], None
            if OSUSUME[0]:
                # 作品ごとに曲を替える（本人の指定・2026-11-17）。上の注記を読むこと
                bdir, kyoku = bgm_folder(a.images, a.bgm_dir)
                sp_b = chapter_spans(cues, chaps, max(eizou, koe)) if chaps else []
                if kyoku and sp_b:
                    bgm, wari_b = bgm_sakuhin_goto(
                        sp_b, bdir, kyoku, en["bgmvol"], max(eizou, koe), min(eizou, koe),
                        en["bgmfade"], work, DOUGA_NA)
                elif not kyoku:
                    say(u"  BGM: 作品ごとの曲が見つかりません（%s）。演出.txt の1曲を流します。"
                        u"曲を入れると、作品ごとに替わります" % (bdir or u"BGM フォルダ"))
            if bgm is None and en.get("bgm"):
                bgm = bgm_wav_ready(en["bgm"], en["bgmvol"],
                                    max(eizou, koe), min(eizou, koe),
                                    en["bgmfade"], work)
            if bgm:
                if en.get("bgmduck"):
                    bgm = bgm_hikaeme(bgm, oto, max(eizou, koe), work)
                kasaneru.append(bgm)
                if wari_b:
                    nkyoku = len(set(k for (_s, _e, _t, k) in wari_b))
                    say(u"  BGM: 作品ごとに曲を替えました（%s の %d曲から %d曲を使用・音量 %.2f・"
                        u"切り替えは %.1f秒かけて重ねる）"
                        % (bdir, len(bgm_folder(a.images, a.bgm_dir)[1]), nkyoku,
                           en["bgmvol"], BGM_KASANE))
                    hyou = [u"# どの区切りに、どの曲を当てたか（make_slideshow.py が書きます）",
                            u"# 曲の並びは動画の名前で決まります。作り直しても同じ曲になります。"]
                    _ok = list(BGM_OOKISA)
                    _hk = [o for o in _ok if o[2] is not None]
                    if _hk:
                        _db = [20.0 * math.log10(max(1e-6, o[3])) for o in _hk]
                        say(u"  BGM の大きさ: どの区切りも、流れる部分の耳の大きさを %.0f LUFS にそろえてから"
                            u"音量 %.2f をかけました（曲ごとに %+.1f〜%+.1f dB 直しています）"
                            % (BGM_LUFS, en["bgmvol"], min(_db), max(_db)))
                    for (st0, en0, ti0, k0) in wari_b:
                        na0 = u"はじめに" if ti0 == MUDAI else ti0.split(u"\\N")[0]
                        hyou.append(u"%s\t%s\t%s" % (mmss(st0), na0, k0))
                        _o = _ok.pop(0) if (_ok and _ok[0][0] == ti0 and _ok[0][1] == k0) else None
                        say(u"    %s  %-26s ← %s%s" % (mmss(st0), na0[:26], k0,
                                                     (u"（%.1f LUFS → %+.1f dB）"
                                                      % (_o[2], 20.0 * math.log10(max(1e-6, _o[3]))))
                                                     if (_o and _o[2] is not None) else u""))
                    try:
                        kd = os.path.join(HERE, KAKUNIN_DIR)
                        if not os.path.isdir(kd):
                            os.makedirs(kd)
                        io.open(os.path.join(kd, u"BGMの割り当て.txt"), "w", encoding="utf-8-sig",
                                newline=u"\r\n").write(u"\n".join(hyou) + u"\n")
                    except Exception:
                        pass
                    if len(set(kyoku)) < len(wari_b):
                        say(u"    （曲が %d曲で、区切りが %d あるので、同じ曲を2回以上使っています。"
                            u"となり合う区切りは別の曲にしています）" % (len(set(kyoku)), len(wari_b)))
                else:
                    say(u"  BGM: %s (音量 %.2f / フェード %.1f秒%s)"
                        % (en["bgm"], en["bgmvol"], en["bgmfade"],
                           u" / 声の間は控えめ" if en.get("bgmduck") else u""))

        if kasaneru:
            mixed = os.path.join(work, "mixed.wav")
            cmd = [need("ffmpeg"), "-y", "-loglevel", "error", "-i", oto]
            # ■ ここで w を使わない（2026-11-18・㉜ で見つけた）。w は画面の幅で、このあと
            #   オープニングを本編の大きさに作り直すときに使う。音のファイル名で上書きしていて
            #   「%d format: a real number is required, not str」で落ちた。
            for _kw in kasaneru:
                cmd += ["-i", _kw]
            n = len(kasaneru) + 1
            cmd += ["-filter_complex",
                    "%samix=inputs=%d:duration=first:normalize=0[a]"
                    % ("".join("[%d:a]" % i for i in range(n)), n),
                    "-map", "[a]", mixed]
            run(cmd)
            oto = mixed
        oto_aac = None
        if yaki:
            oto_aac = os.path.join(work, "oto.m4a")
            run([need("ffmpeg"), "-y", "-loglevel", "error", "-i", oto,
                 "-c:a", "aac", "-b:a", "192k", oto_aac])
        return oto, oto_aac

    from concurrent.futures import ThreadPoolExecutor as _TPE
    _oto_pool = _TPE(max_workers=1)
    _oto_fut = _oto_pool.submit(_oto_tsukuru)

    # 断片づくりは1本ずつが短いので、並べて走らせるとそのぶん速くなる。
    # 絵も長さも違う独立した仕事なので、順番は結果に関係しない。
    if shigoto:
        # 実測：4コアで 4本同時=1.57倍 / 6本同時=1.96倍。
        # ffmpeg 自体がスレッドを使うので、コア数ちょうどより
        # 少し多めに走らせたほうが速かった。
        # 字幕を断片で焼くとき（書き出しの設定で書く）は、コアの数だけ並べ、x264 は1本1スレッド（2026-11-22・
        # 同じ断片48本で 6本×自動 81.5秒 / 4本×1 72.1秒 / 6本×1 74.1秒 / 8本×1 76.9秒・4コア）
        nin = a.jobs if a.jobs > 0 else (
            max(2, min(8, os.cpu_count() or 2)) if yaki else max(2, min(8, int((os.cpu_count() or 2) * 1.5))))
        say(u"  %d本を %d個ずつ並べて作ります" % (len(shigoto), nin))
        t_seg = time.time()
        if nin <= 1:
            for c in shigoto:
                run(c)
        else:
            from concurrent.futures import ThreadPoolExecutor
            shippai = []
            with ThreadPoolExecutor(max_workers=nin) as ex:
                for cmd, r in zip(shigoto, ex.map(_run_quiet, shigoto)):
                    if r is not None:
                        shippai.append((cmd, r))
            if shippai:
                say(shippai[0][1][-2000:])
                die(u"断片を作れませんでした（%d本）。" % len(shippai))
        say(u"  断片 %.1f秒" % (time.time() - t_seg))

    lst = os.path.join(work, "list.txt")
    with io.open(lst, "w", encoding="utf-8", newline="\n") as f:
        for seg in seglist:
            f.write(u"file '%s'\n" % seg.replace("\\", "/").replace("'", "'\\''"))

    silent = os.path.join(work, "silent.mp4")
    run([need("ffmpeg"), "-y", "-loglevel", "error",
         "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", silent])
    say(u"  合計 %d フレーム = %.3f秒" % (sum(frames), sum(frames) / float(fps)))


    oto, oto_aac = _oto_fut.result()
    _oto_pool.shutdown()

    # オープニングを付けるなら、本編の頭をつなぎの色から出す（上の opening_tsunagi。断片で焼くときはもう入っている）
    if op_tsunagi and not yaki:
        # 色つきの fade は yuv444p で出てくるので、yuv420p に戻す（戻さないと動画ぜんぶが High 4:4:4 になっていた）
        vf = vf + u",fade=t=in:st=0:d=%.2f:color=%s,format=yuv420p" % (op_tsunagi[1], op_tsunagi[0])
    tmp_out = os.path.join(work, "out.mp4")
    t_kaki = time.time()
    if yaki:
        say(u"字幕は断片を作るときに焼いてあるので、つないで音を付けます（もう一度書き出しはしません）…")
        run([need("ffmpeg"), "-y", "-loglevel", "error",
             "-i", silent, "-i", oto_aac or oto,
             "-map", "0:v:0", "-map", "1:a:0",
             "-c:v", "copy"] + (["-c:a", "copy"] if oto_aac else ["-c:a", "aac", "-b:a", "192k"]) +
            ["-movflags", "+faststart", tmp_out])
    else:
        say(u"動画を書き出しています (%s / crf %d)。長さ次第で数分かかります…"
            % ((a.preset or mi[u"書き出しの速さ"]), a.crf))
        run_live([need("ffmpeg"), "-y", "-loglevel", "error", "-stats",
             "-i", silent,
             "-i", oto,
             "-map", "0:v:0", "-map", "1:a:0",
             "-vf", vf,
             "-c:v", "libx264", "-preset", (a.preset or mi[u"書き出しの速さ"]),
             "-crf", str(a.crf),
             "-c:a", "aac", "-b:a", "192k",
             "-movflags", "+faststart", tmp_out])
    say(u"  書き出し %.1f秒" % (time.time() - t_kaki))

    # 完成.mp4 がプレイヤーで開かれていても、書き出しを捨てずに済ませる
    final = a.out
    try:
        os.replace(tmp_out, final)
    except OSError:
        base, ext = os.path.splitext(a.out)
        final = None
        for k in range(2, 30):
            cand = u"%s_%d%s" % (base, k, ext)
            try:
                os.replace(tmp_out, cand)
                final = cand
                break
            except OSError:
                continue
        say(u"")
        if final:
            say(u"%s が他のソフトで開かれているようです。" % a.out)
            say(u"代わりに %s として保存しました。" % final)
            say(u"プレイヤーを閉じてから実行すると、%s に上書きされます。" % a.out)
        else:
            die(u"%s を保存できませんでした。プレイヤーなどを閉じてもう一度お試しください。"
                % a.out)

    # おすすめ紹介の回は、頭にオープニングを付ける（上の注記を読むこと）
    op_hikae = os.path.join(HERE, SONOTA_DIR, OP_HIKAE)
    if os.path.exists(op_hikae):
        try:
            os.remove(op_hikae)
        except Exception:
            pass
    if OSUSUME[0] and final and not a.no_opening:
        op_dir, op = opening_sagasu(a.images, a.opening)
        if op:
            say(u"オープニングを頭に付けています: %s" % op)
            op_out, op_byou = opening_tsukeru(final, op, w, h, a.fps, a.crf,
                                              (a.preset or mi[u"書き出しの速さ"]), oto, work,
                                              tsunagi=op_tsunagi)
            if op_out:
                os.replace(op_out, final)
                io.open(op_hikae, "w", encoding="utf-8").write(u"%.3f\n" % op_byou)
                say(u"  オープニング %.1f秒 を付けました。動画の中の時刻は、本編より %.1f秒 後ろになります"
                    u"（確認用/一覧.txt の時刻は本編のまま。説明文.py の目次はこの秒数を足します）"
                    % (op_byou, op_byou))
                if op_tsunagi:
                    say(u"  つなぎ: オープニングの終わり %.1f秒 を%sへ消し、本編の頭 %.1f秒 をその色から出しました"
                        u"（見た目.txt の「オープニングのつなぎ」で 白／黒／なし）"
                        % (op_tsunagi[1], u"白" if op_tsunagi[0] == u"white" else u"黒", op_tsunagi[1]))
            else:
                say(u"  ⚠ オープニングを付けられませんでした。本編だけで保存しています。")
        elif op_dir:
            say(u"オープニング: %s に「1」という名前の動画がありません（本編だけで作りました）" % op_dir)
        else:
            say(u"オープニング: フォルダが見つかりません（置き場所.txt の「オープニング」の行。本編だけで作りました）")

    say(u"")
    say(u"完成しました: " + os.path.join(HERE, final))
    say(u"字幕と音声のタイミング: " + JIKOKU[0])
    if TARINAI:
        say(u"")
        say(u"  ⚠ 指定した見た目が入っていません。足りないもの %d件:" % len(TARINAI))
        for x in TARINAI:
            say(u"     ・" + x)
        say(u"     掲示板から制作パックを落としなおすと、そろいます。")
    if JIKOKU[0].startswith(u"⑥"):
        say(u"")
        say(u"  ⚠ 絵の割り当ては前回のものをそのまま使いました。")
        say(u"     音声や設定を変えたのに絵や尺が古いときは、")
        say(u"     画像割り当て.tsv を消すか --plan を付けて作り直してください。")
        say(u"")
    if JIKOKU[0].startswith(u"③"):
        say(u"")
        say(u"  ⚠ 字幕と音声がずれています。台本を直したのに音声が古いままです。")
        say(u"     メニューの 1 で音声を作り直すと直ります。")
        say(u"     (絵の割り当てや句読点の設定を変えても、このずれは直りません)")
        say(u"")
    # 一覧.txt は必ず書く（採点に要る・ほぼ一瞬）。
    # 1枚ずつの動画は --cuts のときだけ（255本で何分もかかる）。
    try:
        if a.cuts:
            write_cuts(final, rows, starts, ends, chaps=chaps)
        else:
            write_ichiran(rows, starts, ends, chaps=chaps)
        koma_ichiran(rows, starts, ends, cache)
    except Exception as e:
        say(u"確認用の書き出しはできませんでした: %s" % e)
    try:
        irekae_hyou(rows, starts, ends, chaps, images, imgpath, cache, a.images,
                    daiji=daiji)
    except Exception as e:
        say(u"入れ替え表は作れませんでした: %s" % e)
    # おすすめ紹介の回は、スマホで見る・選ぶための材料も作る（上の SUMAHO_DIR の注記）
    if OSUSUME[0] and IREKAE_D[0] and not a.no_sumaho:
        try:
            _opb = 0.0
            if os.path.exists(op_hikae):
                _opb = float(io.open(op_hikae, encoding="utf-8").read().strip() or 0)
            _sp = chapter_spans(cues, chaps, sum(frames) / float(fps)) if chaps else []
            _sm = sumaho_tsukuru(IREKAE_D[0], imgpath, final, _opb, _sp)
            if _sm:
                say(u"%s/%s/ を作りました（作品の絵 %d枚を %d枚の紙に・章ごとの動画 %d本・%.0fMB）。"
                    % (KAKUNIN_NA, SUMAHO_DIR, _sm[0], _sm[1], _sm[2], _sm[3] / 1048576.0))
                say(u"  スマホで見るには、パソコンで制作ボードを開き「スマホ用を上げる」でこのフォルダを選んでください")
        except Exception as e:
            say(u"スマホ用は作れませんでした: %s" % e)
    say(u"絵を差し替えたいときは 画像割り当て.tsv を直して、もう一度 batを実行してください。")


if __name__ == "__main__":
    main()
