// 阅读窗口核心：全局状态、DOM 引用、灯箱与启动入口（由 reader.js 拆分）

        let bookName = '';
        let currentChapter = 0;
        let chapterCount = 0;
        let chapters = [];
        // 全局进度按字数加权：每章字数与全书字数由后端一次返回
        let chapterWords = [];
        let totalWords = 0;
        let wordOffsets = [];
        // 当前章节的上下边界缓存，避免滚动时每帧读取 offsetTop 触发布局计算
        let _chapterBounds = null;
        let currentSectionAnchor = null;
        // PDF 连续页面模式：不把页面重排成文本，按需渲染成图片
        let isPdfMode = false;
        let pdfPageCount = 0;
        let pdfPageSizes = [];
        let pdfOutline = [];
        let pdfCurrentPage = 0;
        let pdfPageRatio = 0;
        let pdfPageEls = [];
        let pdfObserver = null;
        let pdfRenderQueue = [];
        let pdfRenderActive = 0;
        let pdfRendering = new Set();
        let pdfQueued = new Set();
        let pdfRendered = new Set();
        let _pdfScrollTicking = false;
        // 分页图片模式（CBZ）：页面不重排成文本，按需解压为图片
        let isPagedMode = false;
        let pagedPageCount = 0;
        let pagedPageSizes = [];
        let pagedCurrentPage = 0;
        let pagedPageRatio = 0;
        let pagedPageEls = [];
        let pagedObserver = null;
        let pagedRenderQueue = [];
        let pagedRenderActive = 0;
        let pagedRendering = new Set();
        let pagedQueued = new Set();
        let pagedRendered = new Set();
        let autoReadSpeed = 0;
        let autoReadTimer = null;
        let autoReadBadgeTimer = null;
        let savedPosition = 0;
        let readerSettings = {};
        let isDragging = false;
        let _gestureActive = false;
        document.addEventListener('mousedown', function () { _gestureActive = true; }, true);
        document.addEventListener('mouseup', function () { _gestureActive = false; }, true);
        let shortcutSettings = { scroll_up: 'ArrowUp', scroll_down: 'ArrowDown', scroll_lines: 5, prev_chapter: '', next_chapter: '' };
        let loadedStart = 0;
        let loadedEnd = 0;
        let isLoadingMore = false;
        let _lastReadPos = null;
        // 每次加载的章节数量（向下滚动时加载更多章节的批次大小）
        const CHUNK_SIZE = 20;
        // 自动阅读速度范围
        const MIN_AUTO_READ_SPEED = -20;
        const MAX_AUTO_READ_SPEED = 20;
        // 时间更新间隔（毫秒）
        const TIME_UPDATE_INTERVAL = 60000;

        const $el = {
            content: null,
            readerContent: null,
            bookTitle: null,
            progressInfo: null,
            statusStrip: null,
            hudTitle: null,
            hudChapter: null,
            hudSlider: null,
            timeInfo: null,
            tocPanel: null,
            bmPanel: null,
            autoReadBadge: null,
            prevBtn: null,
            nextBtn: null,
            bgOverlay: null
        };

        async function init() {
            $el.content = document.getElementById('contentArea');
            $el.readerContent = document.getElementById('readerContent');
            $el.bookTitle = document.getElementById('bookTitle');
            $el.progressInfo = document.getElementById('progressInfo');
            $el.statusStrip = document.getElementById('statusStrip');
            $el.hudTitle = document.getElementById('hudTitle');
            $el.hudChapter = document.getElementById('hudChapter');
            $el.hudSlider = document.getElementById('hudSlider');
            $el.timeInfo = document.getElementById('timeInfo');
            $el.tocPanel = document.getElementById('tocPanel');
            $el.bmPanel = document.getElementById('bmPanel');
            $el.autoReadBadge = document.getElementById('autoReadBadge');
            $el.prevBtn = document.getElementById('prevBtn');
            $el.nextBtn = document.getElementById('nextBtn');
            $el.bgOverlay = document.getElementById('bgOverlay');

            try { bookName = await api().get_current_book_name(); } catch (e) {}
            if (!bookName) { $el.content.textContent = '未指定书籍'; return; }

            await Promise.all([loadTheme(), loadShortcutSettings(), loadLiteModePreference(), loadBookData()]);
            loadCustomFonts();
            setupProgressHud();
            if (isPdfMode) {
                hidePdfTextTools();
                setupPdfScrollTracking();
            }
            if (isPagedMode) hidePagedTextTools();
            setupScrollTracking();
            setupKeyboard();
            setupContextMenu();
            setupLinkHandler();
            setupDrag();
            setupResize();
            setupSelectionBar();
            _setupAnnoPanel();
            loadAnnotations();
            updateTime();
            setInterval(updateTime, TIME_UPDATE_INTERVAL);
            loadAlwaysOnTopState();
            document.addEventListener('visibilitychange', function() {
                if (!document.hidden) refreshFromMain();
            });
        }

        window.addEventListener('pywebviewready', init);

