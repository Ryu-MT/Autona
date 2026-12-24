LoadEverything().then(() => {
  gsap.config({ nullTargetWarn: false, trialWarn: false });

  const telopElement = document.querySelector(".telop");
  const box = document.querySelector(".telop_box");
  const textElement = document.querySelector(".telop_text");
  const subElement = document.querySelector(".telop_sub");
  const sourceElement = document.querySelector(".telop_source");

  // The first choice of each is the default for a broken value.
  const POSITIONS = ["bottom-center", "bottom-left", "bottom-right",
                     "top-center", "top-left", "top-right"];
  const SIZES = ["medium", "small", "large"];
  const ANIMATIONS = ["slide", "fade", "none"];
  const COLORS = [
    ["--telop-background", "backgroundColor", "#1a2440"],
    ["--telop-accent", "accentColor", "#e8b923"],
    ["--telop-text", "textColor", "#ffffff"],
  ];

  // What should be on screen (null: nothing), and what is. converge() is the
  // only thing that moves the screen: one animation at a time, then it looks
  // at the target again, so the last target always wins.
  let target = null;
  let shown = null; // { shownAt, animation, position }
  let animating = false;
  let style = readStyle();

  // The telop the state holds, and when its time is up.
  let current = null; // { shownAt, deadline (0: none), expired, content }
  let timer = null;
  // Whether a telop that is new to this page may have been shown a while ago:
  // the page has just loaded, or its connection was lost (a show made
  // meanwhile arrives with the state it gets back).
  let catchingUp = true;
  let watchedSocket = null;

  function pick(value, choices) {
    return choices.includes(value) ? value : choices[0];
  }

  function readStyle(raw) {
    const source = raw || {};
    const result = {
      position: pick(source.position, POSITIONS),
      size: pick(source.size, SIZES),
      animation: pick(source.animation, ANIMATIONS),
    };
    for (const [, key, fallback] of COLORS) {
      result[key] = /^#[0-9a-f]{6}$/i.test(source[key]) ? source[key] : fallback;
    }
    return result;
  }

  function applyStyle() {
    telopElement.className = `telop ${style.position} ${style.size}`;
    for (const [property, key] of COLORS) {
      document.documentElement.style.setProperty(property, style[key]);
    }
  }

  function applyContent(content) {
    textElement.textContent = content.text;
    subElement.textContent = content.subText;
    sourceElement.textContent = content.youtube ? "YouTube" : "";
  }

  // The state of a telop that is off screen, per animation.
  function offScreen(animation, position) {
    const distance = position.startsWith("top") ? -60 : 60;
    return { opacity: 0, y: animation === "slide" ? distance : 0 };
  }

  // Written straight to the element, not through gsap: gsap.set() waits for a
  // frame while globals.js holds its timeline, and could land after a later one.
  function place(visible) {
    box.style.transform = "none";
    box.style.opacity = visible ? 1 : 0;
    box.style.visibility = visible ? "visible" : "hidden";
  }

  // Runs one animation, then done(). OBS draws no frames for a source that is
  // not in the scene, so gsap stops there; the timer ends the animation anyway,
  // and nothing is left to play when the scene comes back.
  function animate(from, to, duration, ease, done) {
    animating = true;
    const end = () => {
      if (!animating) return;
      clearTimeout(guard);
      gsap.killTweensOf(box);
      animating = false;
      done();
      converge();
    };
    const guard = setTimeout(end, duration * 1000 + 300);
    gsap.fromTo(box, from, { ...to, duration, ease, onComplete: end });
  }

  const ON_SCREEN = { opacity: 1, y: 0 };

  function enter() {
    shown = { shownAt: target.shownAt, animation: style.animation, position: style.position };
    applyStyle();
    applyContent(target);
    if (style.animation === "none") {
      place(true);
      return;
    }
    box.style.opacity = 0;
    box.style.visibility = "visible";
    animate(offScreen(style.animation, style.position), ON_SCREEN, 0.4, "power2.out",
            () => place(true));
  }

  function leave() {
    const { animation, position } = shown;
    const done = () => {
      place(false);
      shown = null;
    };
    if (animation === "none") {
      done();
      converge();
      return;
    }
    animate(ON_SCREEN, offScreen(animation, position), 0.3, "power2.in", done);
  }

  function converge() {
    if (animating) return;
    if (shown && (!target || target.shownAt !== shown.shownAt)) {
      leave();
    } else if (target && !shown) {
      enter();
    } else if (target) {
      // The same telop: a change of style applies without entering again.
      shown.animation = style.animation;
      shown.position = style.position;
      applyStyle();
      applyContent(target);
    }
  }

  function aim() {
    target = current && !current.expired ? current.content : null;
    converge();
  }

  function expire() {
    current.expired = true;
    aim();
  }

  function watchConnection() {
    const socket = window.tshSocket;
    if (!socket || socket === watchedSocket) return;
    watchedSocket = socket;
    let settled = null;
    socket.on("disconnect", () => {
      clearTimeout(settled);
      catchingUp = true;
    });
    socket.on("connect", () => {
      clearTimeout(settled);
      settled = setTimeout(() => { catchingUp = false; }, 2000);
    });
  }

  // Reads the state's telop. Time is counted from when a show arrives (another
  // computer's clock may differ); only one that may be older (catchingUp) is
  // measured from shownAt.
  function read(telop) {
    watchConnection();
    const late = catchingUp;
    if (!watchedSocket || watchedSocket.connected) catchingUp = false;
    // A YouTube comment has a look of its own. It comes with the telop it is
    // for, and is on the element only from enter(): what is leaving keeps its.
    const youtube = Boolean(telop && telop.source === "youtube");
    const look = youtube && telop.commentStyle ? telop.commentStyle
      : telop && telop.style;
    if (look) style = readStyle(look);

    const visible = Boolean(telop && telop.visible &&
      typeof telop.text === "string" && telop.text);
    if (!visible) {
      clearTimeout(timer);
      current = null;
      aim();
      return;
    }

    const content = {
      shownAt: telop.shownAt,
      text: telop.text,
      subText: typeof telop.subText === "string" ? telop.subText : "",
      youtube,
    };
    if (current && current.content.shownAt === content.shownAt) {
      current.content = content;
      aim();
      return;
    }

    clearTimeout(timer);
    current = { content, expired: false };
    const duration = Number(telop.seconds) > 0 ? Number(telop.seconds) * 1000 : 0;
    if (duration) {
      const left = late
        ? Math.min(duration, Number(telop.shownAt) + duration - Date.now())
        : duration;
      if (left > 0) {
        timer = setTimeout(expire, left);
      } else {
        current.expired = true;
      }
    }
    aim();
  }

  Start = async () => {};

  Update = async (event) => {
    read(event.data.telop);
  };
});
