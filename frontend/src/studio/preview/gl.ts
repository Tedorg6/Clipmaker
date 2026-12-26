// The preview compositor (WebGL2). Each clip on screen is framed into its own texture the way the export
// frames it (crop, two people stacked, or the whole picture over a blurred, slightly darker copy); two clips
// in a transition are mixed with the same formulas as ffmpeg's xfade, measured against ffmpeg's output.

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
  } else {                                                          // circleopen
    vec2 px = uv * u_size;
    float dist = length(px - u_size * 0.5) / length(u_size * 0.5);
    float s = smoothstep(0.0, 1.0, clamp(dist + (p - 0.5) * 3.0, 0.0, 1.0));
    c = mix(B(uv), A(uv), s);
  }
  o = vec4(clamp(c, 0.0, 1.0), 1.0);
}`;

export const XFADE_KINDS: Record<string, number> = { fade: 0, fadeblack: 1, fadewhite: 2, slideleft: 3, slideup: 4, wipeleft: 5, zoomin: 6, circleopen: 7 };

export type Rect = [number, number, number, number]; // x, y, w, h in 0..1

type Program = { prog: WebGLProgram; loc: (name: string) => WebGLUniformLocation | null };

function compile(gl: WebGL2RenderingContext, frag: string): Program {
  const make = (type: number, src: string) => {
    const s = gl.createShader(type)!;
    gl.shaderSource(s, src);
    gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s) ?? "shader failed");
    return s;
  };
  const prog = gl.createProgram()!;
  gl.attachShader(prog, make(gl.VERTEX_SHADER, VERT));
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

  dispose(): void {
    for (const t of this.targets.values()) t.dispose();
    for (const tex of this.videoTex.values()) this.gl.deleteTexture(tex);
    this.targets.clear();
    this.videoTex.clear();
    // The context is left alone: the same canvas can get a new compositor (React mounts twice in development),
    // and a lost context couldn't be used again. It goes when the canvas does.
  }
}
