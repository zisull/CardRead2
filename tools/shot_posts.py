"""为 CardRead Pro 发布帖截取 5 张真实软件截图。

用法：
    .venv/Scripts/python.exe tools/shot_posts.py

特点：
  - 真实 pywebview 窗口（frameless / text_select），与正式版一致
  - 用 ctypes GetWindowRect + PIL ImageGrab 抓窗口矩形
  - 全部图片等比缩放到宽度 <= 1200px
  - 书架临时书在结束后从库中移除，恢复原状

用法附加参数：
    --keep-books   保留临时导入的书籍（默认结束会删除）
    --no-probe     跳过逐张非空白校验
"""
import ctypes
import os
import sys
import time
from ctypes import wintypes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

import webview  # noqa: E402
from PIL import Image, ImageDraw, ImageFont, ImageGrab, ImageStat  # noqa: E402

from src.web.api import Api  # noqa: E402
from src.web.native_window import window_handle  # noqa: E402

OUT_DIR = r'C:\Users\zisul\Desktop\CardRead配图'
STATIC = os.path.join(ROOT, 'src', 'web', 'static')
SEED_DIR = os.path.join(ROOT, 'tools', '_shot_books')
MAX_W = 1200
WIN_W, WIN_H = 1280, 860
READER_W, READER_H = 1080, 820
READ_BOOK = '第01章-兰汤试锋'

# ---------------------------------------------------------------------------
# 临时书籍：公有领域经典节选，用于把书架填满、让全库检索有真实结果
# ---------------------------------------------------------------------------
SEED_BOOKS = {
    '西游记.md': '''第一回 灵根育孕源流出

诗曰：混沌未分天地乱，茫茫渺渺无人见。自从盘古破鸿蒙，开辟从兹清浊辨。覆载群生仰至仁，发明万物皆成善。欲知造化会元功，须看西游释厄传。

盖闻天地之数，有十二万九千六百岁为一元。将一元分为十二会，乃子、丑、寅、卯、辰、巳、午、未、申、酉、戌、亥之十二支也。每会该一万八百岁。且就一日而论：子时得阳气，而丑则鸡鸣；寅不通光，而卯则日出；辰时食后，而巳则挨排；日午天中，而未则西蹉；申时晡而日落酉，戌黄昏而人定亥。

第二回 悟彻菩提真妙理

却说美猴王荣归故里，自剿了混世魔王，夺了一口大刀，逐日操演武艺，教小猴砍竹为标，削木为刀，治旗幡，打哨子，一进一退，安营下寨，顽耍多时。忽然静坐处思想道：我等在此恐作耍成真，或惊动人王，或有禽王、兽王认此犯头，说我们操兵造反，兴师来相杀，汝等都是竹竿木刀，如何对敌？须得锋利剑戟方可。

第三回 四海千山皆拱伏

却说那猴王得了如意金箍棒，抖动起来，木瓜一般的粗细，两头是两个金箍，中间乃一段乌铁，紧挨箍有镌成的一行字，唤作如意金箍棒，重一万三千五百斤。''',

    '红楼梦.md': '''第一回 甄士隐梦幻识通灵

此开卷第一回也。作者自云：因曾历过一番梦幻之后，故将真事隐去，而借通灵之说，撰此石头记一书也。故曰甄士隐云云。但书中所记何事何人？自又云：今风尘碌碌，一事无成，忽念及当日所有之女子，一一细考较去，觉其行止见识，皆出于我之上。何我堂堂须眉，诚不若彼裙钗哉？实愧则有余，悔又无益之大无可如何之日也！

第二回 贾夫人仙逝扬州城

却说雨村忙回头看时，不是别人，乃是当日同僚一案参革的号张如圭者。他本系此地人，革后家居，今打听得都中奏准起复旧员之信，他便四下里寻情找门路，忽遇见雨村，故忙道喜。二人见了礼，张如圭便将此信告诉雨村，雨村自是欢喜，忙忙的叙了两句，遂作别各自回家。

第三回 托内兄如海荐西宾

却说贾雨村进了都中，先在荣国府谋了一个闲职，每日寅时起身，到府中画卯。这荣国府自国初以来，已传了五代，如今贾赦、贾政二人袭爵，家政事务，俱由贾政料理。''',

    '三国演义.md': '''第一回 宴桃园豪杰三结义

话说天下大势，分久必合，合久必分。周末七国分争，并入于秦。及秦灭之后，楚、汉分争，又并入于汉。汉朝自高祖斩白蛇而起义，一统天下，后来光武中兴，传至献帝，遂分为三国。推其致乱之由，殆始于桓、灵二帝。桓帝禁锢善类，崇信宦官。

第二回 张翼德怒鞭督邮

却说董卓在洛阳，闻袁绍等各路兵马到来，聚众商议。其时天下大乱，群雄并起，各据一方，互相攻伐。刘备、关羽、张飞自桃园结义以来，同生共死，情同手足，虽兵微将寡，却立志匡扶汉室。

第三回 议温明董卓叱丁原

且说董卓字仲颖，陇西临洮人也，官拜河东太守。卓幼时好武，膂力过人，能左右驰射。及长，随军征讨羌胡，屡立战功，因此得拜前将军。''',

    '水浒传.md': '''第一回 张天师祈禳瘟疫

话说大宋仁宗天子在位，嘉祐三年三月三日五更三点，天子驾坐紫宸殿，受百官朝贺。但见：祥云迷凤阁，瑞气罩龙楼。含烟御柳拂旌旗，带露宫花迎剑戟。天香影里，玉簪朱履聚丹墀；仙乐声中，绣袄锦衣扶御驾。

第二回 王教头私走延安府

却说王都尉当日晚间，陪着端王饮酒。端王说起昨日闲来，偶至后花园，见一对鸳鸯在水面交欢，心中欢喜，遂命匠人打造一对玉盏。正说之间，忽见教头王进立于阶下。端王道：你来得正好，且教我使一回棒。

第三回 史大郎夜走华阴县

话说史进回到庄上，父子二人抱头大哭。史太公道：我儿，你如今犯了人命官司，官司追捕紧急，如何是好？史进道：父亲放心，孩儿自有道理。''',

    '史记精选.md': '''项羽本纪

项籍者，下相人也，字羽。初起时，年二十四。其季父项梁，梁父即楚将项燕，为秦将王翦所戮者也。项氏世世为楚将，封于项，故姓项氏。

项籍少时，学书不成，去；学剑，又不成。项梁怒之。籍曰：书足以记名姓而已。剑一人敌，不足学，学万人敌。于是项梁乃教籍兵法，籍大喜，略知其意，又不肯竟学。

秦始皇帝游会稽，渡浙江，梁与籍俱观。籍曰：彼可取而代也。梁掩其口，曰：毋妄言，族矣！梁以此奇籍。籍长八尺余，力能扛鼎，才气过人，虽吴中子弟皆已惮籍矣。

陈涉世家

陈胜者，阳城人也，字涉。吴广者，阳夏人也，字叔。陈涉少时，尝与人佣耕，辍耕之垄上，怅恨久之，曰：苟富贵，无相忘。佣者笑而应曰：若为佣耕，何富贵也？陈涉太息曰：嗟乎，燕雀安知鸿鹄之志哉！''',

    '唐诗三百首.md': '''第一章 静夜思

床前明月光，疑是地上霜。举头望明月，低头思故乡。

第二章 春晓

春眠不觉晓，处处闻啼鸟。夜来风雨声，花落知多少。

第三章 登鹳雀楼

白日依山尽，黄河入海流。欲穷千里目，更上一层楼。

第四章 江雪

千山鸟飞绝，万径人踪灭。孤舟蓑笠翁，独钓寒江雪。

第五章 将进酒（节选）

君不见黄河之水天上来，奔流到海不复回。君不见高堂明镜悲白发，朝如青丝暮成雪。人生得意须尽欢，莫使金樽空对月。天生我材必有用，千金散尽还复来。''',
}


def log(msg):
    print(f'[shot] {msg}', flush=True)


def ensure_seed_books(api):
    os.makedirs(SEED_DIR, exist_ok=True)
    paths = []
    for name, content in SEED_BOOKS.items():
        p = os.path.join(SEED_DIR, name)
        with open(p, 'w', encoding='utf-8') as f:
            f.write(content)
        paths.append(p)
    existing = {b['name'] for b in api.get_books()}
    added = [os.path.splitext(os.path.basename(p))[0] for p in paths
             if os.path.splitext(os.path.basename(p))[0] not in existing]
    if added:
        r = api.import_books([p for p in paths if os.path.splitext(os.path.basename(p))[0] in added])
        log(f'import seed books: {r}')
    else:
        log('seed books already in library')
    return added


def build_index(api):
    r = api.start_index_all()
    log(f'index start: {r}')
    for _ in range(60):
        st = api.get_index_job_status()
        if not st.get('running'):
            log(f'index done: {st}')
            return
        time.sleep(0.5)


def js(window, script):
    return window.evaluate_js(script)


def wait_main_ready(window, timeout=45):
    probe = ("JSON.stringify({nav:typeof navTo==='function',pyw:!!window.pywebview,"
             "books:(typeof books!=='undefined'&&books)?books.length:-1,"
             "rows:document.querySelectorAll('#bookList .book-row,#bookList .nv-card,"
             "#bookList .s3-item,#bookList .s3-card,#bookList .sd-row,#bookList .sd-card,"
             "#bookList .vn-card').length,"
             "empty:!!document.querySelector('#bookList .empty-state')})")
    end = time.time() + timeout
    last = ''
    while time.time() < end:
        time.sleep(0.6)
        try:
            last = js(window, probe)
            d = __import__('json').loads(last)
            if d['nav'] and d['pyw'] and d['books'] > 0 and d['rows'] > 0 and not d['empty']:
                log(f'main ready: {last}')
                return True
        except Exception:
            pass
    log(f'main NOT ready: {last}')
    return False


def wait_reader_ready(window, timeout=45):
    probe = ("JSON.stringify({title:document.getElementById('bookTitle').textContent,"
             "len:document.getElementById('contentArea').innerText.length,"
             "loading:document.getElementById('loadingOverlay').classList.contains('hidden'),"
             "ps:document.querySelectorAll('#contentArea p').length})")
    end = time.time() + timeout
    last = ''
    while time.time() < end:
        time.sleep(0.6)
        try:
            last = js(window, probe)
            d = __import__('json').loads(last)
            if d['len'] > 80 and d['ps'] > 0 and d['loading']:
                log(f'reader ready: {last}')
                return True
        except Exception:
            pass
    log(f'reader NOT ready: {last}')
    return False


def grab_img(window):
    hwnd = window_handle(window)
    if not hwnd:
        raise RuntimeError('no hwnd')
    user32 = ctypes.windll.user32
    try:
        user32.ShowWindow(hwnd, 9)          # SW_RESTORE
        user32.SetForegroundWindow(hwnd)
        user32.BringWindowToTop(hwnd)
    except Exception:
        pass
    time.sleep(0.7)
    r = wintypes.RECT()
    user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r))
    bbox = (r.left, r.top, r.right, r.bottom)
    if bbox[2] <= bbox[0] or bbox[3] <= bbox[1]:
        raise RuntimeError(f'bad rect {bbox}')
    img = ImageGrab.grab(bbox=bbox).convert('RGB')
    return img


def is_blank(img):
    small = img.resize((80, 60))
    stat = ImageStat.Stat(small)
    # 全白 / 全黑 / 几乎单色都视为空白
    if min(stat.stddev) < 3:
        return True
    ex = small.getextrema()
    if all(hi - lo < 12 for lo, hi in ex):
        return True
    return False


def save_img(img, name):
    os.makedirs(OUT_DIR, exist_ok=True)
    if img.width > MAX_W:
        h = int(img.height * MAX_W / img.width)
        img = img.resize((MAX_W, h), Image.LANCZOS)
    path = os.path.join(OUT_DIR, name)
    img.save(path, 'PNG')
    log(f'saved {path}  {img.width}x{img.height}  blank={is_blank(img)}')
    return path, img.size


def font(size, bold=True):
    for p in (r'C:\Windows\Fonts\msyhbd.ttc', r'C:\Windows\Fonts\msyh.ttc'):
        if os.path.isfile(p):
            try:
                return ImageFont.truetype(p, size, index=0)
            except Exception:
                pass
    return ImageFont.load_default()


def compose_layouts(tiles):
    """2x2 拼图，宽度 <= 1200px，每格上方标注布局中文名。"""
    labels = [('nautical', '航海志 · 航海主题'),
              ('vinyl', '黑胶片 · 复古唱片'),
              ('elegant', '极简风 · 留白编号'),
              ('gallery', '仪表盘 · HUD 控制台')]
    pad, gap, label_h = 12, 12, 34
    cw = (MAX_W - pad * 2 - gap) // 2
    # 用第一张推算缩略图高度
    th = int(cw * tiles[0][1].height / tiles[0][1].width)
    ch = th + label_h
    total_h = pad * 2 + ch * 2 + gap
    canvas = Image.new('RGB', (MAX_W, total_h), (16, 16, 24))
    draw = ImageDraw.Draw(canvas)
    f = font(18, True)
    for i, (layout, img) in enumerate(tiles):
        row, col = divmod(i, 2)
        x = pad + col * (cw + gap)
        y = pad + row * (ch + gap)
        # 标签条
        draw.rounded_rectangle([x, y, x + cw, y + label_h - 4], radius=6,
                               fill=(32, 32, 48))
        text = dict(labels)[layout]
        draw.text((x + 10, y + 6), text, font=f, fill=(235, 235, 245))
        thumb = img.resize((cw, th), Image.LANCZOS)
        canvas.paste(thumb, (x, y + label_h))
    return canvas


# ---------------------------------------------------------------------------
def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    api = Api()
    # 清理上次异常退出可能残留的临时书，保证从干净状态开始
    for _name in SEED_BOOKS:
        try:
            api.delete_book(os.path.splitext(_name)[0])
        except Exception:
            pass
    api._invalidate_books_cache()
    added_books = ensure_seed_books(api)
    api.get_books()  # 刷新缓存
    build_index(api)

    added_anno_ids = []

    # pywebview 要求 start() 之前创建好所有窗口；work() 在线程里不能再 create_window
    r = api.open_book(READ_BOOK)
    log(f'open_book: {r}')
    main_win = webview.create_window(
        'CardRead Pro - 主界面',
        url='file:///' + os.path.join(STATIC, 'nautical.html').replace('\\', '/'),
        js_api=api, width=WIN_W, height=WIN_H, x=60, y=40,
        frameless=True, easy_drag=False, text_select=True,
        background_color='#0c0c14')
    api._window = main_win
    reader = webview.create_window(
        f'📖 {READ_BOOK}',
        url='file:///' + os.path.join(STATIC, 'reader.html').replace('\\', '/'),
        js_api=api, width=READER_W, height=READER_H, x=100, y=60,
        frameless=True, easy_drag=False, text_select=True,
        background_color='#0c0c14')

    def work():
        nonlocal added_anno_ids

        # ===== 01 主界面 + 02 四套布局 =====
        if not wait_main_ready(main_win):
            log('WARN: main window not ready, still capturing')
        time.sleep(0.8)
        save_img(grab_img(main_win), '01-主界面.png')

        tiles = []
        # 每次都换 URL，避免 load_url 到相同地址时 pywebviewready 不重发
        for layout in ('vinyl', 'elegant', 'gallery', 'nautical'):
            path = os.path.join(STATIC, layout + '.html')
            log(f'load layout {layout}')
            main_win.load_url('file:///' + path.replace('\\', '/'))
            time.sleep(1.2)
            if not wait_main_ready(main_win, timeout=25):
                log(f'WARN: {layout} not ready')
            time.sleep(0.8)
            tiles.append((layout, grab_img(main_win)))
        order = {'nautical': 0, 'vinyl': 1, 'elegant': 2, 'gallery': 3}
        tiles.sort(key=lambda t: order[t[0]])
        save_img(compose_layouts(tiles), '02-四套布局.png')

        # ===== 05 全库检索（复用主窗口） =====
        js(main_win, "navTo('search');")
        time.sleep(0.6)
        js(main_win, """
        (function(){
          var i = document.getElementById('saInput');
          if (!i) return 'NO_INPUT';
          i.value = '人';
          i.dispatchEvent(new Event('input', {bubbles:true}));
          return i.value;
        })()
        """)
        for _ in range(20):
            time.sleep(0.5)
            try:
                n = int(js(main_win, "document.querySelectorAll('#saResults .sa-hit').length"))
                if n >= 3:
                    break
            except Exception:
                pass
        log('search hits: ' + str(js(main_win, "document.querySelectorAll('#saResults .sa-hit').length")))
        time.sleep(0.5)
        save_img(grab_img(main_win), '05-全库检索.png')

        # ===== 03 / 04 阅读页（切换到 reader 窗口） =====
        if not wait_reader_ready(reader):
            log('WARN: reader not ready')
        time.sleep(0.8)

        # --- 03：真实批注 + 真实选区浮出工具条 ---
        anno = api.add_annotation(READ_BOOK, 0,
                                  '雨丝斜穿竹篱，打湿檐下晾着的白兰。',
                                  0, '这段环境描写很有画面感，雨中的药庐氛围拉满。', 'yellow')
        log(f'add_annotation: {anno}')
        if anno.get('success'):
            added_anno_ids.append(anno['id'])
        js(reader, 'loadAnnotations();')
        time.sleep(0.8)
        js(reader, """
        (function(){
          var panel = document.getElementById('annoPanel');
          if (panel && !panel.classList.contains('active')) toggleAnnotations();
          var mark = document.getElementById('contentArea').querySelector('mark.anno-mark');
          if (mark) mark.scrollIntoView({block:'start'});
          return mark ? mark.textContent : 'NO_MARK';
        })()
        """)
        time.sleep(0.6)
        sel_info = js(reader, r"""
        (function(){
          var c = document.getElementById('contentArea');
          var ps = Array.prototype.slice.call(c.querySelectorAll('p'));
          var cand = [];
          for (var i=0;i<ps.length;i++){
            var p = ps[i];
            var rect = p.getBoundingClientRect();
            if (rect.top > 150 && rect.bottom < window.innerHeight - 60 &&
                p.innerText.length > 40 && p.firstChild && p.firstChild.nodeType===3) {
              cand.push(p);
            }
          }
          if (!cand.length) return 'NO_CAND';
          var p = cand[0];
          var node = p.firstChild;
          var t = node.textContent;
          // 取中段一句，避开左侧批注面板
          var s = Math.max(0, Math.floor(t.length/2));
          var e = Math.min(t.length, s + 12);
          while (s>0 && /[，。、；：\s]/.test(t.charAt(s))) s--;
          e = Math.min(t.length, s + 12);
          var range = document.createRange();
          range.setStart(node, s); range.setEnd(node, e);
          var sel = window.getSelection();
          sel.removeAllRanges(); sel.addRange(range);
          document.dispatchEvent(new MouseEvent('mouseup', {bubbles:true}));
          return JSON.stringify({quote:t.slice(s,e), top:range.getBoundingClientRect().top});
        })()
        """)
        log('selection: ' + str(sel_info))
        time.sleep(0.6)
        bar = js(reader, "document.getElementById('selBar').className")
        log('selBar: ' + str(bar))
        save_img(grab_img(reader), '03-划线批注.png')

        # --- 04：朗读高亮 + 速度徽章（注入视觉状态，无 MiMo Key） ---
        js(reader, """
        (function(){
          var panel = document.getElementById('annoPanel');
          if (panel) panel.classList.remove('active');
          window.getSelection().removeAllRanges();
          var bar = document.getElementById('selBar');
          if (bar) bar.classList.remove('active');
          var c = document.getElementById('contentArea');
          c.querySelectorAll('.tts-current').forEach(function(el){el.classList.remove('tts-current');});
          var ps = Array.prototype.slice.call(c.querySelectorAll('p'));
          var picked = null;
          for (var i=0;i<ps.length;i++){
            var r = ps[i].getBoundingClientRect();
            if (r.top > 130 && r.bottom < window.innerHeight - 70 && ps[i].innerText.length > 30){
              picked = ps[i]; break;
            }
          }
          if (!picked) picked = ps[1] || ps[0];
          if (picked) picked.classList.add('tts-current');
          if (typeof _setTtsBadge === 'function') {
            _setTtsBadge('🔊 朗读中 · 1.5×', true);
          } else {
            var b = document.getElementById('ttsBadge');
            var l = document.getElementById('ttsBadgeText');
            if (l) l.textContent = '🔊 朗读中 · 1.5×';
            if (b) b.classList.add('active');
          }
          return picked ? picked.innerText.slice(0,30) : 'NO_P';
        })()
        """)
        time.sleep(0.8)
        save_img(grab_img(reader), '04-朗读高亮.png')
        reader.destroy()
        main_win.destroy()

    webview.start(work)

    # 恢复：移除临时批注与临时书籍
    if '--keep-books' not in sys.argv:
        for aid in added_anno_ids:
            try:
                api.remove_annotation(aid)
            except Exception:
                pass
        for name in added_books:
            try:
                api.delete_book(name)
            except Exception as e:
                log(f'cleanup failed for {name}: {e}')
        log('cleanup done')


if __name__ == '__main__':
    main()
