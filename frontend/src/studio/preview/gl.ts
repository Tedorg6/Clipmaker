// The preview compositor (WebGL2). Each clip on screen is framed into its own texture the way the export
// frames it (crop, two people stacked, or the whole picture over a blurred, slightly darker copy); two clips
// in a transition are mixed the way ffmpeg's xfade mixes them, measured against ffmpeg's output. Looks,
// adjustments and effects are passes between the two, in the export's order.

const VERT = `#version 300 es
in vec2 a_pos;
uniform vec4 u_dst;   // x, y, w, h of the target, 0 to 1, top left origin
uniform vec4 u_src;   // u, v, w, h of the texture, 0 to 1, top left origin
uniform float u_flip; // 1 drawing to the screen, 0 drawing into a texture
out vec2 v_uv;
void main() {
  vec2 p = u_dst.xy + a_pos * u_dst.zw;
  float y = mix(p.y * 2.0 - 1.0, 1.0 - p.y * 2.0, u_flip);
  gl_Position = vec4(p.x * 2.0 - 1.0, y, 0.0, 1.0);
  v_uv = u_src.xy + a_pos * u_src.zw;
}`;

// Like VERT, but the unit square goes through a 2D matrix to target pixels: a picture moved, grown and turned.
const VERT_PLACE = `#version 300 es
in vec2 a_pos;
uniform mat3 u_m;     // unit square -> target pixels, top left origin
uniform vec2 u_size;  // the target's size in pixels
uniform vec4 u_src;
uniform float u_flip;
out vec2 v_uv;
void main() {
  vec2 p = (u_m * vec3(a_pos, 1.0)).xy / u_size;
  float y = mix(p.y * 2.0 - 1.0, 1.0 - p.y * 2.0, u_flip);
  gl_Position = vec4(p.x * 2.0 - 1.0, y, 0.0, 1.0);
  v_uv = u_src.xy + a_pos * u_src.zw;
}`;

// An opaque picture laid over the target at an opacity (premultiplied, blended ONE / ONE_MINUS_SRC_ALPHA), as
// ffmpeg's overlay lays a faded picture over the background.
const PLACE = `#version 300 es
precision highp float;
in vec2 v_uv;
uniform sampler2D u_tex;
uniform float u_alpha;
out vec4 o;
void main() { o = vec4(texture(u_tex, v_uv).rgb * u_alpha, u_alpha); }`;

const COPY = `#version 300 es
precision highp float;
in vec2 v_uv;
uniform sampler2D u_tex;
uniform float u_add;
out vec4 o;
void main() { vec4 c = texture(u_tex, v_uv); o = vec4(clamp(c.rgb + u_add, 0.0, 1.0), 1.0); }`;

// One direction of a Gaussian blur (run twice). Sigma in texels of the texture being blurred.
const BLUR = `#version 300 es
precision highp float;
in vec2 v_uv;
uniform sampler2D u_tex;
uniform vec2 u_step;
uniform float u_sigma;
out vec4 o;
void main() {
  vec3 sum = vec3(0.0);
  float total = 0.0;
  int r = int(min(ceil(u_sigma * 3.0), 40.0));
  for (int i = -40; i <= 40; i++) {
    if (i < -r || i > r) continue;
    float w = exp(-float(i * i) / (2.0 * u_sigma * u_sigma));
    sum += texture(u_tex, v_uv + u_step * float(i)).rgb * w;
    total += w;
  }
  o = vec4(sum / total, 1.0);
}`;

// The export's transitions are ffmpeg's xfade filter. These shaders are written here to give the same pictures
// (frontend/e2e/parity.spec.ts compares them with the export); no ffmpeg code is used. p is the progress as
// xfade counts it: 1 when the transition starts, 0 when it ends. a is the clip going out.
// - xfade works on 8-bit limited-range YUV and dips to Y 0 (black) or Y 255 (white), with chroma 127; those are
//   past video black and white, so a dip reaches full black or white before its middle. The dips are worked
//   out the same way here: to YUV (BT.601, which is how the untagged export is read), ffmpeg's sums, each
//   result cut down to a whole number as C does, and back. Near black, a level or two shows.
// - zoomin takes the nearest pixel at ceil(u * (w - 1)) of the zoomed position, not a smoothed one.
const XFADE = `#version 300 es
precision highp float;
in vec2 v_uv;
uniform sampler2D u_a;
uniform sampler2D u_b;
uniform float u_p;
uniform int u_kind;
uniform vec2 u_size;
out vec4 o;
vec3 A(vec2 uv) { return texture(u_a, uv).rgb; }
vec3 B(vec2 uv) { return texture(u_b, uv).rgb; }
vec3 toYuv(vec3 c) {
  float y = dot(c, vec3(0.299, 0.587, 0.114));
  return floor(vec3(16.0 + 219.0 * y, 128.0 + 224.0 * (c.b - y) / 1.772, 128.0 + 224.0 * (c.r - y) / 1.402) + 0.5);
}
vec3 toRgb(vec3 v) {
  float y = (v.x - 16.0) / 219.0, u = (v.y - 128.0) / 224.0, w = (v.z - 128.0) / 224.0;
  return vec3(y + 1.402 * w, y - 0.344136 * u - 0.714136 * w, y + 1.772 * u);
}
vec3 dip(float luma) {
  vec3 bg = vec3(luma, 127.0, 127.0);
  vec3 a = toYuv(A(v_uv)), b = toYuv(B(v_uv));
  float sa = smoothstep(0.8, 1.0, u_p), sb = smoothstep(0.2, 1.0, u_p);
  vec3 r = (a * sa + bg * (1.0 - sa)) * u_p + (bg * sb + b * (1.0 - sb)) * (1.0 - u_p);
  return toRgb(floor(r));
}
void main() {
  vec2 uv = v_uv;
  float p = u_p;
  vec3 c;
  if (u_kind == 0) c = mix(B(uv), A(uv), p);                       // fade
  else if (u_kind == 1) c = dip(0.0);                               // fadeblack
  else if (u_kind == 2) c = dip(255.0);                             // fadewhite
  else if (u_kind == 3) { float z = uv.x - p; c = z >= 0.0 ? B(vec2(z, uv.y)) : A(vec2(z + 1.0, uv.y)); }  // slideleft
  else if (u_kind == 4) { float z = uv.y - p; c = z >= 0.0 ? B(vec2(uv.x, z)) : A(vec2(uv.x, z + 1.0)); }  // slideup
  else if (u_kind == 5) c = uv.x > p ? B(uv) : A(uv);              // wipeleft
  else if (u_kind == 6) {                                           // zoomin
    float zf = smoothstep(0.5, 1.0, p);
    vec2 q = 0.5 + (floor(uv * u_size) / u_size - 0.5) * zf;       // this pixel, numbered as ffmpeg does
    vec3 zoomed = A((ceil(q * (u_size - 1.0)) + 0.5) / u_size);
    c = mix(B(uv), zoomed, smoothstep(0.0, 0.5, p));
  } else if (u_kind == 7) {                                         // circleopen
    vec2 px = uv * u_size;
    float dist = length(px - u_size * 0.5) / length(u_size * 0.5);
    float s = smoothstep(0.0, 1.0, clamp(dist + (p - 0.5) * 3.0, 0.0, 1.0));
    c = mix(B(uv), A(uv), s);
  } else if (u_kind == 8) { float z = uv.x + p; c = z < 1.0 ? B(vec2(z, uv.y)) : A(vec2(z - 1.0, uv.y)); }  // slideright
  else if (u_kind == 9) { float z = uv.y + p; c = z < 1.0 ? B(vec2(uv.x, z)) : A(vec2(uv.x, z - 1.0)); }   // slidedown
  else if (u_kind == 10) {                                          // smoothleft: B sweeps in from the right, softly
    float s = smoothstep(0.0, 1.0, 1.0 + floor(uv.x * u_size.x) / u_size.x - p * 2.0);
    c = mix(A(uv), B(uv), s);
  } else if (u_kind == 11) {                                        // hblur: each pixel averages the row ahead of it
    float prog = p <= 0.5 ? p * 2.0 : (1.0 - p) * 2.0;
    float size = 1.0 + floor(floor(u_size.x / 2.0) * prog);
    float x0 = floor(uv.x * u_size.x);
    float x1 = min(x0 + size, u_size.x);                            // the row ends: fewer pixels to average
    vec3 sa = vec3(0.0), sb = vec3(0.0);
    for (int i = 0; i < 64; i++) {
      float x = x0 + (x1 - x0) * (float(i) + 0.5) / 64.0;
      vec2 q = vec2(x / u_size.x, uv.y);
      sa += A(q); sb += B(q);
    }
    c = mix(sb, sa, p) / 64.0;
  } else if (u_kind == 12) {                                        // pixelize: one pixel per square, squares grow then shrink
    float d = min(p, 1.0 - p);
    float dist = ceil(d * 50.0) / 50.0;
    float sq = 2.0 * dist * min(u_size.x, u_size.y) / 20.0;
    vec2 px = floor(uv * u_size);
    vec2 s = dist > 0.0 ? min(floor((floor(px / sq) + 0.5) * sq), u_size - 1.0) : px;
    vec2 q = (s + 0.5) / u_size;
    c = mix(B(q), A(q), p);
  } else {                                                          // squeezeh: the old picture flattens to a line
    float y = floor(uv.y * u_size.y);
    float z = 0.5 + (y / u_size.y - 0.5) / p;
    c = (z < 0.0 || z > 1.0) ? B(uv) : A(vec2(uv.x, (roundEven(z * (u_size.y - 1.0)) + 0.5) / u_size.y));
  }
  o = vec4(clamp(c, 0.0, 1.0), 1.0);
}`;

export const XFADE_KINDS: Record<string, number> = {
  fade: 0, fadeblack: 1, fadewhite: 2, slideleft: 3, slideup: 4, wipeleft: 5, zoomin: 6, circleopen: 7,
  slideright: 8, slidedown: 9, smoothleft: 10, hblur: 11, pixelize: 12, squeezeh: 13,
};

// Look and adjustments, the first step after framing: the 3D table (grade.ts, the same as the export's .cube,
// read with trilinear interpolation as lut3d's interp=trilinear) and then sharpening, the export's 3 by 3 kernel
// (centre 8 + 4n, sides -n, over 8) at the export's pixel spacing.
const GRADE = `#version 300 es
precision highp float;
precision highp sampler3D;
in vec2 v_uv;
uniform sampler2D u_tex;
uniform sampler3D u_lut;
uniform bool u_lutOn;
uniform float u_lutSize;
uniform float u_n;
uniform vec2 u_px;
out vec4 o;
vec3 L(vec2 uv) {
  vec3 c = texture(u_tex, uv).rgb;
  if (!u_lutOn) return c;
  return texture(u_lut, (c * (u_lutSize - 1.0) + 0.5) / u_lutSize).rgb;
}
void main() {
  vec3 c = L(v_uv);
  if (u_n > 0.0) {
    vec3 s = L(v_uv + vec2(u_px.x, 0.0)) + L(v_uv - vec2(u_px.x, 0.0)) + L(v_uv + vec2(0.0, u_px.y)) + L(v_uv - vec2(0.0, u_px.y));
    c += u_n / 8.0 * (4.0 * c - s);
  }
  o = vec4(clamp(c, 0.0, 1.0), 1.0);
}`;

// The steps that work on one pixel at a time, each as the export does it:
// 1 vignette (ffmpeg's: cos(angle * d)^4, d from whole-pixel offsets, the result cut down to a whole level),
// 2 grain (blend grainmerge: picture + level - 128, the grain picture enlarged by nearest neighbour),
// 3 RGB split (rgbashift: red from the right, blue from the left, edges repeated), 4 flash (colorlevels:
// the output's black raised to the flash's level), 5 black and white (the look's luma weights).
const FX = `#version 300 es
precision highp float;
in vec2 v_uv;
uniform sampler2D u_tex;
uniform highp sampler2D u_noise;
uniform int u_mode;
uniform vec2 u_size;
uniform vec2 u_noiseSize;
uniform float u_a;
out vec4 o;
void main() {
  vec3 c = texture(u_tex, v_uv).rgb;
  if (u_mode == 1) {
    vec2 d = trunc(floor(v_uv * u_size) - u_size * 0.5);
    float dn = length(d) / length(u_size * 0.5);
    float k = cos(u_a * dn);
    float f = dn > 1.0 ? 0.0 : (k * k) * (k * k);
    c = floor(c * 255.0 * f + 0.001) / 255.0;
  } else if (u_mode == 2) {
    vec2 x = floor(v_uv * u_size);
    float n = texelFetch(u_noise, ivec2(floor((x + 0.5) * u_noiseSize / u_size)), 0).r;
    float level = clamp(floor(128.0 + u_a * n * 128.0 + 0.5), 0.0, 255.0);
    c = c + (level - 128.0) / 255.0;
  } else if (u_mode == 3) {
    float dx = u_a / u_size.x;
    c = vec3(texture(u_tex, v_uv + vec2(dx, 0.0)).r, c.g, texture(u_tex, v_uv - vec2(dx, 0.0)).b);
  } else if (u_mode == 4) {
    c = u_a + c * (1.0 - u_a);
  } else if (u_mode == 5) {
    c = vec3(dot(c, vec3(0.2126, 0.7152, 0.0722)));
  }
  o = vec4(clamp(c, 0.0, 1.0), 1.0);
}`;
export const FX_MODES = { vignette: 1, grain: 2, rgbsplit: 3, flash: 4, mono: 5 } as const;

export type Rect = [number, number, number, number]; // x, y, w, h in 0..1

type Program = { prog: WebGLProgram; loc: (name: string) => WebGLUniformLocation | null };

function compile(gl: WebGL2RenderingContext, frag: string, vert = VERT): Program {
  const make = (type: number, src: string) => {
    const s = gl.createShader(type)!;
    gl.shaderSource(s, src);
    gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s) ?? "shader failed");
    return s;
  };
  const prog = gl.createProgram()!;
  gl.attachShader(prog, make(gl.VERTEX_SHADER, vert));
  gl.attachShader(prog, make(gl.FRAGMENT_SHADER, frag));
  gl.bindAttribLocation(prog, 0, "a_pos");
  gl.linkProgram(prog);
  if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(prog) ?? "link failed");
  const cache = new Map<string, WebGLUniformLocation | null>();
  return {
    prog,
    loc: (name) => {
      if (!cache.has(name)) cache.set(name, gl.getUniformLocation(prog, name));
      return cache.get(name)!;
    },
  };
}

export class Target {
  tex: WebGLTexture;
  fbo: WebGLFramebuffer;
  constructor(private gl: WebGL2RenderingContext, public w: number, public h: number) {
    this.tex = gl.createTexture()!;
    gl.bindTexture(gl.TEXTURE_2D, this.tex);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, w, h, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
    setLinear(gl);
    this.fbo = gl.createFramebuffer()!;
    gl.bindFramebuffer(gl.FRAMEBUFFER, this.fbo);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, this.tex, 0);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
  }
  dispose(): void {
    this.gl.deleteTexture(this.tex);
    this.gl.deleteFramebuffer(this.fbo);
  }
}

function setLinear(gl: WebGL2RenderingContext): void {
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
}

export class Compositor {
  readonly gl: WebGL2RenderingContext;
  private copy: Program;
  private blur: Program;
  private xfade: Program;
  private gradeProg: Program;
  private fxProg: Program;
  private placeProg: Program;
  private pictures = new Map<string, WebGLTexture>();
  private lutTex: WebGLTexture | null = null;
  private lutData: Float32Array | null = null;
  private noiseTex = new Map<string, WebGLTexture>();
  private quad: WebGLVertexArrayObject;
  private videoTex = new Map<HTMLVideoElement, WebGLTexture>();
  private targets = new Map<string, Target>();

  constructor(canvas: HTMLCanvasElement) {
    // preserveDrawingBuffer: the picture stays when the page is redrawn without a new frame (a sheet opening over it).
    const gl = canvas.getContext("webgl2", { alpha: false, antialias: false, preserveDrawingBuffer: true });
    if (!gl) throw new Error("WebGL2 isn't available");
    this.gl = gl;
    this.copy = compile(gl, COPY);
    this.blur = compile(gl, BLUR);
    this.xfade = compile(gl, XFADE);
    this.gradeProg = compile(gl, GRADE);
    this.fxProg = compile(gl, FX);
    this.placeProg = compile(gl, PLACE, VERT_PLACE);
    this.quad = gl.createVertexArray()!;
    gl.bindVertexArray(this.quad);
    const buf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([0, 0, 1, 0, 0, 1, 1, 1]), gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
  }

  /** A texture of the given size, kept for reuse under `name`. */
  target(name: string, w: number, h: number): Target {
    const t = this.targets.get(name);
    if (t && t.w === w && t.h === h) return t;
    t?.dispose();
    const fresh = new Target(this.gl, Math.max(1, Math.round(w)), Math.max(1, Math.round(h)));
    this.targets.set(name, fresh);
    return fresh;
  }

  /** The video's current frame as a texture. */
  upload(video: HTMLVideoElement): WebGLTexture | null {
    if (video.readyState < 2 || !video.videoWidth) return this.videoTex.get(video) ?? null;
    const gl = this.gl;
    let tex = this.videoTex.get(video);
    if (!tex) {
      tex = gl.createTexture()!;
      this.videoTex.set(video, tex);
      gl.bindTexture(gl.TEXTURE_2D, tex);
      setLinear(gl);
    }
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, video);
    return tex;
  }

  /** A still picture (a background) as a texture, kept under `key`; made by `make` the first time. */
  picture(key: string, make: () => TexImageSource | null): WebGLTexture | null {
    const had = this.pictures.get(key);
    if (had) return had;
    const src = make();
    if (!src) return null;
    const gl = this.gl;
    const tex = gl.createTexture()!;
    gl.bindTexture(gl.TEXTURE_2D, tex);
    setLinear(gl);
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, src);
    if (this.pictures.size >= 6) {
      const [k, old] = this.pictures.entries().next().value!;
      gl.deleteTexture(old);
      this.pictures.delete(k);
    }
    this.pictures.set(key, tex);
    return tex;
  }

  /**
   * Lay `tex` (its `src` part) over the target: w x h target pixels, its middle at (cx, cy), turned `deg`
   * degrees clockwise, at `alpha`. Flip by giving `src` a negative width or height.
   */
  place(tex: WebGLTexture, target: Target | null, cx: number, cy: number, w: number, h: number, deg: number, alpha: number, src: Rect = [0, 0, 1, 1]): void {
    const gl = this.gl;
    this.bindTarget(target);
    const p = this.placeProg;
    gl.useProgram(p.prog);
    const r = (deg * Math.PI) / 180;
    const c = Math.cos(r);
    const sn = Math.sin(r);
    // Columns: where the square's x and y edges go, then where its corner goes.
    gl.uniformMatrix3fv(p.loc("u_m"), false, [c * w, sn * w, 0, -sn * h, c * h, 0, cx - 0.5 * c * w + 0.5 * sn * h, cy - 0.5 * sn * w - 0.5 * c * h, 1]);
    gl.uniform2f(p.loc("u_size"), target ? target.w : gl.drawingBufferWidth, target ? target.h : gl.drawingBufferHeight);
    gl.uniform4f(p.loc("u_src"), ...src);
    gl.uniform1f(p.loc("u_flip"), target ? 0 : 1);
    gl.uniform1f(p.loc("u_alpha"), Math.max(0, Math.min(1, alpha)));
    gl.bindVertexArray(this.quad);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.uniform1i(p.loc("u_tex"), 0);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    gl.disable(gl.BLEND);
  }

  forget(video: HTMLVideoElement): void {
    const tex = this.videoTex.get(video);
    if (tex) this.gl.deleteTexture(tex);
    this.videoTex.delete(video);
  }

  private bindTarget(target: Target | null): void {
    const gl = this.gl;
    gl.bindFramebuffer(gl.FRAMEBUFFER, target ? target.fbo : null);
    gl.viewport(0, 0, target ? target.w : gl.drawingBufferWidth, target ? target.h : gl.drawingBufferHeight);
  }

  private use(p: Program, target: Target | null, dst: Rect, src: Rect): void {
    const gl = this.gl;
    gl.useProgram(p.prog);
    gl.uniform4f(p.loc("u_dst"), ...dst);
    gl.uniform4f(p.loc("u_src"), ...src);
    gl.uniform1f(p.loc("u_flip"), target ? 0 : 1);
    gl.bindVertexArray(this.quad);
  }

  clear(target: Target | null, rgb: [number, number, number] = [0, 0, 0]): void {
    const gl = this.gl;
    this.bindTarget(target);
    gl.clearColor(rgb[0], rgb[1], rgb[2], 1);
    gl.clear(gl.COLOR_BUFFER_BIT);
  }

  /** Draw part of a texture (`src`) into part of the target (`dst`), optionally darker or lighter. */
  draw(tex: WebGLTexture, target: Target | null, dst: Rect, src: Rect = [0, 0, 1, 1], add = 0): void {
    const gl = this.gl;
    this.bindTarget(target);
    this.use(this.copy, target, dst, src);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.uniform1i(this.copy.loc("u_tex"), 0);
    gl.uniform1f(this.copy.loc("u_add"), add);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  }

  /** Blur a target in place (via a second texture), sigma in its own pixels. */
  blurInPlace(t: Target, scratch: Target, sigma: number): void {
    const gl = this.gl;
    for (const [from, to, step] of [
      [t, scratch, [1 / t.w, 0]],
      [scratch, t, [0, 1 / t.h]],
    ] as const) {
      this.bindTarget(to);
      this.use(this.blur, to, [0, 0, 1, 1], [0, 0, 1, 1]);
      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, from.tex);
      gl.uniform1i(this.blur.loc("u_tex"), 0);
      gl.uniform2f(this.blur.loc("u_step"), step[0], step[1]);
      gl.uniform1f(this.blur.loc("u_sigma"), Math.max(0.5, sigma));
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    }
  }

  /** Mix two framed clips; `progress` is ffmpeg's (1 at the start of the transition, 0 at the end). */
  /** `size`: the export's frame in pixels. The formulas that pick pixels (zoomin) work on its grid, so they
   * pick the same pixels as the export does whatever size the preview is. */
  mix(a: Target, b: Target, target: Target | null, kind: string, progress: number, size: [number, number]): void {
    const gl = this.gl;
    this.bindTarget(target);
    this.use(this.xfade, target, [0, 0, 1, 1], [0, 0, 1, 1]);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, a.tex);
    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_2D, b.tex);
    gl.uniform1i(this.xfade.loc("u_a"), 0);
    gl.uniform1i(this.xfade.loc("u_b"), 1);
    gl.uniform1f(this.xfade.loc("u_p"), progress);
    gl.uniform1i(this.xfade.loc("u_kind"), XFADE_KINDS[kind] ?? 0);
    gl.uniform2f(this.xfade.loc("u_size"), size[0], size[1]);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    gl.activeTexture(gl.TEXTURE0);
  }

  /** The look's 3D table (RGBA floats, red fastest), uploaded again only when it changes. */
  private lut(data: Float32Array, size: number): WebGLTexture {
    const gl = this.gl;
    if (!this.lutTex) {
      this.lutTex = gl.createTexture()!;
      gl.bindTexture(gl.TEXTURE_3D, this.lutTex);
      gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      for (const w of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T, gl.TEXTURE_WRAP_R]) gl.texParameteri(gl.TEXTURE_3D, w, gl.CLAMP_TO_EDGE);
    }
    if (this.lutData !== data) {
      gl.bindTexture(gl.TEXTURE_3D, this.lutTex);
      gl.texImage3D(gl.TEXTURE_3D, 0, gl.RGBA16F, size, size, size, 0, gl.RGBA, gl.FLOAT, data);
      this.lutData = data;
    }
    return this.lutTex;
  }

  /** Look table (or none) and sharpening, from `src` into `dst`. `px`: one export pixel, as a share of the frame. */
  grade(src: Target, dst: Target, table: Float32Array | null, tableSize: number, sharpen: number, px: [number, number]): void {
    const gl = this.gl;
    const tex = table ? this.lut(table, tableSize) : null;
    this.bindTarget(dst);
    this.use(this.gradeProg, dst, [0, 0, 1, 1], [0, 0, 1, 1]);
    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_3D, tex);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, src.tex);
    gl.uniform1i(this.gradeProg.loc("u_tex"), 0);
    gl.uniform1i(this.gradeProg.loc("u_lut"), 1);
    gl.uniform1i(this.gradeProg.loc("u_lutOn"), tex ? 1 : 0);
    gl.uniform1f(this.gradeProg.loc("u_lutSize"), tableSize);
    gl.uniform1f(this.gradeProg.loc("u_n"), sharpen);
    gl.uniform2f(this.gradeProg.loc("u_px"), px[0], px[1]);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  }

  /** Grain for one of its frames (unit noise, -1 to 1), kept by size and frame. */
  noise(key: string, w: number, h: number, make: () => Float32Array): WebGLTexture {
    let tex = this.noiseTex.get(key);
    if (tex) return tex;
    const gl = this.gl;
    tex = gl.createTexture()!;
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.R32F, w, h, 0, gl.RED, gl.FLOAT, make());
    if (this.noiseTex.size >= 8) {
      const [k, old] = this.noiseTex.entries().next().value!;
      gl.deleteTexture(old);
      this.noiseTex.delete(k);
    }
    this.noiseTex.set(key, tex);
    return tex;
  }

  /** One of the per-pixel steps (FX_MODES) from `src` into `dst`. `size`: the export frame in pixels. */
  fx(src: Target, dst: Target, mode: keyof typeof FX_MODES, amount: number, size: [number, number], noise?: { tex: WebGLTexture; w: number; h: number }): void {
    const gl = this.gl;
    this.bindTarget(dst);
    this.use(this.fxProg, dst, [0, 0, 1, 1], [0, 0, 1, 1]);
    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_2D, noise ? noise.tex : null);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, src.tex);
    gl.uniform1i(this.fxProg.loc("u_tex"), 0);
    gl.uniform1i(this.fxProg.loc("u_noise"), 1);
    gl.uniform1i(this.fxProg.loc("u_mode"), FX_MODES[mode]);
    gl.uniform2f(this.fxProg.loc("u_size"), size[0], size[1]);
    gl.uniform2f(this.fxProg.loc("u_noiseSize"), noise?.w ?? 1, noise?.h ?? 1);
    gl.uniform1f(this.fxProg.loc("u_a"), amount);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  }

  dispose(): void {
    if (this.lutTex) this.gl.deleteTexture(this.lutTex);
    for (const tex of this.noiseTex.values()) this.gl.deleteTexture(tex);
    this.noiseTex.clear();
    for (const tex of this.pictures.values()) this.gl.deleteTexture(tex);
    this.pictures.clear();
    for (const t of this.targets.values()) t.dispose();
    for (const tex of this.videoTex.values()) this.gl.deleteTexture(tex);
    this.targets.clear();
    this.videoTex.clear();
    // The context is left alone: the same canvas can get a new compositor (React mounts twice in development),
    // and a lost context couldn't be used again. It goes when the canvas does.
  }
}
