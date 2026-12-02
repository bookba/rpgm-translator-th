//=============================================================================
// RPGMTR_ThaiFix.js  (ใส่ให้อัตโนมัติโดย RPGM Translator TH)
//=============================================================================
/*:
 * @plugindesc แก้การแสดงภาษาไทย: ฟอนต์ไทย, สระ/วรรณยุกต์ไม่ลอย ไม่เลยขอบ (RPGM Translator TH)
 * @target MZ
 * @author RPGM Translator TH
 * @help
 * - ใช้ฟอนต์ไทย fonts/RPGMTR_Thai.ttf (Noto Sans Thai, SIL OFL) ก่อนฟอนต์เกม
 *   ตัวอักษรญี่ปุ่น/อังกฤษยังใช้ฟอนต์เดิมของเกม
 * - MV วาดข้อความทีละตัวอักษร ทำให้สระบน/ล่างและวรรณยุกต์แยกจากพยัญชนะ (ลอย ซ้อน เพี้ยน)
 *   ปลั๊กอินนี้วาดพยัญชนะพร้อมสระ/วรรณยุกต์ของมันเป็นก้อนเดียว
 * - ข้อความไทยย่อขนาดลงเล็กน้อยและจัดให้อยู่กลางบรรทัด เพื่อไม่ให้วรรณยุกต์ซ้อนสระบน
 *   (เช่น นี้ ที่ สิ้น) ถูกตัดที่ขอบบนของกล่องข้อความ และสระล่างไม่ถูกตัดขอบล่าง
 * ลบปลั๊กอินนี้ได้ใน Plugin Manager หรือกด "คืนค่าไฟล์เกมเป็นต้นฉบับ" ในโปรแกรม
 */
(function () {
  "use strict";
  var FACE = "RPGMTR_Thai";
  var URL = "fonts/RPGMTR_Thai.ttf";
  var TOP = 1.06;   // สระบน + วรรณยุกต์ซ้อน สูงสุดเหนือเส้นฐาน (เท่าของขนาดฟอนต์)
  var BOT = 0.27;   // สระล่าง ต่ำสุดใต้เส้นฐาน
  var THAI = /[฀-๿]/;
  var MARK = /[ัำ-ฺ็-๎]/;   // สระบน/ล่าง วรรณยุกต์ (และ ำ) ที่ต้องติดกับพยัญชนะ
  var PH = "\uE0F0", CLUSTER = null;
  var IS_MZ = typeof Utils !== "undefined" && Utils.RPGMAKER_NAME === "MZ";

  // ---------------------------------------------------------------- โหลดฟอนต์
  var loaded = false, t0 = Date.now();
  try {
    if (typeof FontFace !== "undefined" && document.fonts) {
      var ff = new FontFace(FACE, "url(" + URL + ")");
      document.fonts.add(ff);
      ff.load().then(function () { loaded = true; }, function () { loaded = true; });
    } else if (typeof Graphics !== "undefined" && Graphics.loadFont) {
      Graphics.loadFont(FACE, URL);
      loaded = true;
    } else {
      loaded = true;
    }
  } catch (e) { loaded = true; }

  try { console.log("[RPGMTR_ThaiFix] โหลดแล้ว (" + (IS_MZ ? "MZ" : "MV") + ")"); } catch (e) { /* ignore */ }
  if (typeof Scene_Boot !== "undefined") {
    // ป้าย [TH] ท้ายชื่อหน้าต่างเกม = ตัวแก้ภาษาไทยทำงานอยู่
    var _bootStart = Scene_Boot.prototype.start;
    Scene_Boot.prototype.start = function () {
      _bootStart.apply(this, arguments);
      try { if (document.title.indexOf("[TH]") < 0) document.title = document.title + " [TH]"; } catch (e) { /* ignore */ }
    };
    var _bootReady = Scene_Boot.prototype.isReady;
    Scene_Boot.prototype.isReady = function () {
      return _bootReady.call(this) && (loaded || Date.now() - t0 > 8000);
    };
  }

  // ---------------------------------------------------------------- ใช้ฟอนต์ไทยก่อนฟอนต์เกม
  if (IS_MZ && typeof Game_System !== "undefined" && Game_System.prototype.mainFontFace) {
    var _mff = Game_System.prototype.mainFontFace;
    Game_System.prototype.mainFontFace = function () {
      var f = _mff.call(this);
      return f.indexOf(FACE) >= 0 ? f : FACE + ", " + f;
    };
  }
  if (typeof Window_Base !== "undefined" && Window_Base.prototype.standardFontFace) {
    var _sff = Window_Base.prototype.standardFontFace;
    Window_Base.prototype.standardFontFace = function () {
      var f = _sff.call(this);
      return f.indexOf(FACE) >= 0 ? f : FACE + ", " + f;
    };
  }

  // ---------------------------------------------------------------- ขนาด/ตำแหน่งข้อความไทย
  function thaiSize(bmp) {
    var fs = bmp.fontSize, ow = bmp.outlineWidth || 0;
    var lh = Math.max(36, fs * 1.3);
    var t = Math.floor((lh - ow) / (TOP + BOT));
    return Math.max(Math.round(fs * 0.7), Math.min(fs, t));
  }
  function hasThai(text) { return text != null && THAI.test(String(text)); }

  function withThaiFace(bmp) {
    // บางเกม/ปลั๊กอินตั้งฟอนต์เองโดยไม่ผ่าน standardFontFace -> บังคับใช้ฟอนต์ไทยกับข้อความไทยที่นี่
    var f = bmp.fontFace || "";
    if (f.indexOf(FACE) < 0) bmp.fontFace = FACE + ", " + (f || "sans-serif");
    return f;
  }
  var _drawText = Bitmap.prototype.drawText;
  Bitmap.prototype.drawText = function (text, x, y, maxWidth, lineHeight, align) {
    text = unPH(text);
    if (!hasThai(text)) return _drawText.call(this, text, x, y, maxWidth, lineHeight, align);
    var face = withThaiFace(this);
    try { return thaiDraw.call(this, text, x, y, maxWidth, lineHeight, align); } finally { this.fontFace = face; }
  };
  function thaiDraw(text, x, y, maxWidth, lineHeight, align) {
    var fs = this.fontSize, ow = this.outlineWidth || 0;
    var ts = thaiSize(this);
    lineHeight = lineHeight || fs;
    // เส้นฐานที่เกมจะใช้ (ตามขนาดใหม่) กับเส้นฐานที่ทำให้สระ/วรรณยุกต์อยู่ในบรรทัดพอดี
    var base = IS_MZ ? lineHeight / 2 + ts * 0.35 : lineHeight - (lineHeight - ts * 0.7) / 2;
    var room = lineHeight - ow - (TOP + BOT) * ts;
    var want = ow / 2 + Math.max(0, room / 2) + TOP * ts;
    this.fontSize = ts;
    try {
      _drawText.call(this, text, x, y + Math.round(want - base), maxWidth, lineHeight, align);
    } finally {
      this.fontSize = fs;
    }
  }
  var _measure = Bitmap.prototype.measureTextWidth;
  Bitmap.prototype.measureTextWidth = function (text) {
    text = unPH(text);
    if (!hasThai(text)) return _measure.call(this, text);
    var fs = this.fontSize, face = withThaiFace(this);
    this.fontSize = thaiSize(this);
    try { return _measure.call(this, text); } finally { this.fontSize = fs; this.fontFace = face; }
  };

  // ---------------------------------------------------------------- วาดพยัญชนะ+สระ+วรรณยุกต์เป็นก้อนเดียว
  // MV: processNormalCharacter วาดทีละตัวอักษร (ทั้งของเกมเองและของปลั๊กอินข้อความ เช่น MPP_MessageEX, aligncenter)
  // ห่อทุก processNormalCharacter: ถ้าตัวถัดไปเป็นสระ/วรรณยุกต์ ให้ปลั๊กอินเห็นพยัญชนะ+สระ+วรรณยุกต์เป็น "ตัวอักษรเดียว"
  // (แทนที่ชั่วคราวด้วยอักษรพิเศษ PH แล้ว drawText/measureTextWidth แปลงกลับเป็นก้อนจริง)
  function wrapPNC(proto) {
    if (!proto || !proto.hasOwnProperty("processNormalCharacter") || proto.processNormalCharacter._rpgmtr) return;
    var orig = proto.processNormalCharacter;
    var f = function (textState) {
      var t = textState.text, i = textState.index;
      if (CLUSTER !== null || typeof t !== "string" || !THAI.test(t[i] || "") || !MARK.test(t[i + 1] || "")) {
        return orig.apply(this, arguments);
      }
      var j = i + 1;
      while (j < t.length && MARK.test(t[j])) j++;
      CLUSTER = t.slice(i, j);
      textState.text = t.slice(0, i) + PH + t.slice(j);
      try {
        return orig.apply(this, arguments);
      } finally {
        var used = textState.index - i;          // ปกติ = 1
        textState.text = t;
        textState.index = j + Math.max(0, used - 1);
        CLUSTER = null;
      }
    };
    f._rpgmtr = true;
    proto.processNormalCharacter = f;
  }
  function unPH(text) {
    return (CLUSTER !== null && typeof text === "string" && text.indexOf(PH) >= 0) ? text.split(PH).join(CLUSTER) : text;
  }
  if (typeof Window_Base !== "undefined" && !Window_Base.prototype.flushTextState) {
    var wrapAll = function () {
      wrapPNC(Window_Base.prototype);
      Object.getOwnPropertyNames(window).forEach(function (k) {
        if (/^Window_/.test(k)) {
          try { var c = window[k]; if (typeof c === "function" && c.prototype) wrapPNC(c.prototype); } catch (e) { /* ignore */ }
        }
      });
    };
    wrapAll();
    // เผื่อปลั๊กอินที่โหลดทีหลัง/สร้างหน้าต่างเองตอนเริ่มเกม
    if (typeof Scene_Boot !== "undefined") {
      var _bootCreate = Scene_Boot.prototype.create;
      Scene_Boot.prototype.create = function () { wrapAll(); return _bootCreate.apply(this, arguments); };
    }
  }
  // MZ: กล่องข้อความวาดทีละตัวอักษร (flush ทุกตัว) -> ห้ามตัดก่อนสระ/วรรณยุกต์
  if (typeof Window_Message !== "undefined" && Window_Message.prototype.canBreakHere) {
    var _cbh = Window_Message.prototype.canBreakHere;
    Window_Message.prototype.canBreakHere = function (textState) {
      if (textState && textState.text && MARK.test(textState.text[textState.index] || "")) return false;
      return _cbh.apply(this, arguments);
    };
  }

  // ทางสำรองสำหรับปลั๊กอินที่วาดทีละตัวเอง: ถ้าถูกสั่งวาดสระ/วรรณยุกต์เดี่ยวๆ ต่อจากพยัญชนะ
  // ให้วาดคู่กับพยัญชนะตัวก่อนหน้าในที่เดิม แล้วเก็บเฉพาะส่วนสระ/วรรณยุกต์ (ไม่วาดพยัญชนะซ้ำ)
  var ONLY_MARKS = /^[ัำ-ฺ็-๎]+$/;
  var ZERO_W = /^[ัิ-ฺ็-๎]+$/;
  function copyFont(dst, src) {
    dst.fontFace = src.fontFace; dst.fontSize = src.fontSize; dst.fontItalic = src.fontItalic;
    if ("fontBold" in src) dst.fontBold = src.fontBold;
    dst.textColor = src.textColor; dst.outlineColor = src.outlineColor; dst.outlineWidth = src.outlineWidth;
  }
  var _drawText2 = Bitmap.prototype.drawText;
  Bitmap.prototype.drawText = function (text, x, y, maxWidth, lineHeight, align) {
    text = unPH(text);
    var s = text == null ? "" : String(text);
    var last = this._rpgmtrLast;
    if (last && ONLY_MARKS.test(s) && last.y === y && Math.abs(last.x + last.w - x) <= 3 &&
        last.font === this.fontFace + this.fontSize && !this._rpgmtrInner) {
      var cl = last.s + s, pad = 10, lh = lineHeight || last.lh;
      var w = Math.ceil(this.measureTextWidth(cl)) + pad * 2;
      var tmp = new Bitmap(w, Math.ceil(lh) + pad * 2);
      copyFont(tmp, this);
      tmp._rpgmtrInner = true;
      tmp.drawText(cl, pad, pad, w, lh, "left");
      var ctx = tmp._context;
      ctx.save();
      ctx.globalCompositeOperation = "destination-out";
      tmp.textColor = "rgba(0,0,0,1)"; tmp.outlineColor = "rgba(0,0,0,1)";
      tmp.drawText(last.s, pad, pad, w, lh, "left");
      ctx.restore();
      this.blt(tmp, 0, 0, tmp.width, tmp.height, last.x - pad, y - pad);
      if (tmp.destroy) tmp.destroy();
      last.s = cl;
      if (!ZERO_W.test(s)) last.w = this.measureTextWidth(cl);
      return;
    }
    _drawText2.call(this, text, x, y, maxWidth, lineHeight, align);
    if (!this._rpgmtrInner && s.length && s.length <= 3 && THAI.test(s.slice(-1)) && (!align || align === "left")) {
      this._rpgmtrLast = { s: s, x: x, y: y, w: this.measureTextWidth(s), lh: lineHeight, font: this.fontFace + this.fontSize };
    } else if (!this._rpgmtrInner) {
      this._rpgmtrLast = null;
    }
  };
  var _measure2 = Bitmap.prototype.measureTextWidth;
  Bitmap.prototype.measureTextWidth = function (text) {
    if (text != null && ZERO_W.test(String(text))) return 0;   // สระบน/ล่าง วรรณยุกต์ ไม่กินที่
    return _measure2.apply(this, arguments);
  };
  ["clear", "clearRect"].forEach(function (m) {
    var f = Bitmap.prototype[m];
    if (f) Bitmap.prototype[m] = function () { this._rpgmtrLast = null; return f.apply(this, arguments); };
  });
})();
