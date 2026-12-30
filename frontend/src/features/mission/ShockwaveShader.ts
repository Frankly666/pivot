/** WebGL optical ring renderer. The snapshot is uploaded once per wave. */
export interface ShockwaveFrame {
  readonly x: number
  readonly y: number
  readonly radius: number
  readonly scale: number
  readonly aspect: number
  readonly energy: number
  readonly dark: boolean
  readonly colors: Float32Array
}

export interface ShockwaveRenderer {
  readonly available: boolean
  uploadSnapshot(snapshot: HTMLCanvasElement): boolean
  clear(): void
  render(frame: ShockwaveFrame): boolean
  resize(width: number, height: number): void
  destroy(): void
}

export const SHOCKWAVE_BAND_PX = 250

const VERTEX = `attribute vec2 aPosition;
varying vec2 vUv;
void main() { vUv = aPosition * 0.5 + 0.5; gl_Position = vec4(aPosition, 0.0, 1.0); }`

export const SHOCKWAVE_FRAGMENT_SOURCE = `precision highp float;
varying vec2 vUv;
uniform sampler2D uTexture;
uniform vec2 uResolution;
uniform vec4 uWave;
uniform vec4 uParams;
uniform vec2 uBandSq;
uniform vec3 uStops[4];
uniform float uAspect;
uniform float uEnergy;
uniform float uDark;

vec3 spectrum(float d) {
  vec3 c = mix(uStops[0],uStops[1],smoothstep(-144.,-28.,d));
  c = mix(c,uStops[2],smoothstep(-68.,62.,d));
  return mix(c,uStops[3],smoothstep(52.,177.,d));
}

void main() {
  vec2 px = vUv * uResolution;
  vec2 delta = (px - uWave.xy) * vec2(uAspect, 1.);
  float span2 = dot(delta, delta);
  if (span2 < uBandSq.x || span2 > uBandSq.y) discard;
  float span = sqrt(span2);
  float d = (span - uWave.z) * uParams.x;
  vec2 normal = normalize(vec2(delta.x * uAspect, delta.y));
  float s = (d - 1.) * 0.01470588235;
  float lens = 4.71 * s * exp(0.5 - 0.5 * s * s) * uEnergy;
  float envelope = exp(d * d * uParams.y) * uEnergy;
  float crest = exp(-d * d * 0.0018) * uEnergy;
  vec2 edge = min(px, uResolution - px) * uParams.x;
  vec2 face = 1. - smoothstep(vec2(0.), vec2(19.), edge);
  vec2 bevel = sign(uResolution * 0.5 - px) * face * face;
  float rim = max(face.x, face.y);
  vec2 shift = (normal * lens - bevel * envelope * 6.) * uParams.zw;
  vec3 paper = vec3(
    texture2D(uTexture, clamp(vUv - shift * 1.08, 0.0, 1.0)).r,
    texture2D(uTexture, clamp(vUv - shift, 0.0, 1.0)).g,
    texture2D(uTexture, clamp(vUv - shift * 0.92, 0.0, 1.0)).b
  );
  vec3 light = spectrum(d);
  vec3 color;
  if (uDark > 0.5) {
    float strength = (0.42 + 0.10 * smoothstep(20., 100., d)) * envelope;
    color = 1. - (1. - paper) * (1. - light * strength);
    color = mix(color, vec3(1.), 0.42 * rim * rim * envelope);
    color = min(vec3(1.0), color + vec3(0.92, 0.96, 1.0) * (0.09 * crest));
  } else {
    color = mix(paper, paper * min(light * 1.17, vec3(1.)), 0.23 * envelope);
    color = mix(color, vec3(1.), 0.43 * rim * rim * envelope);
    color = mix(color, vec3(1.0), 0.14 * crest);
  }
  float activity = max(clamp(abs(lens) * 0.42, 0.0, 1.0), clamp(envelope * 1.35, 0.0, 1.0));
  float bandFade = 1. - smoothstep(140., 250., abs(d));
  float cover = smoothstep(0.015, 0.28, activity) * bandFade * smoothstep(0., 0.16, uEnergy);
  gl_FragColor = vec4(color * cover, cover);
}`

const VERTEX_300 = `#version 300 es\n${VERTEX.replace('attribute', 'in').replace('varying', 'out')}`
const FRAGMENT_300 = `#version 300 es\n${SHOCKWAVE_FRAGMENT_SOURCE.replace('varying vec2 vUv;', 'in vec2 vUv; out vec4 fragColor;').replace(/texture2D/g, 'texture').replace('gl_FragColor', 'fragColor')}`

function compile(gl: WebGLRenderingContext, type: number, source: string): WebGLShader | null {
  const shader = gl.createShader(type)
  if (!shader) return null
  gl.shaderSource(shader, source)
  gl.compileShader(shader)
  if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) { gl.deleteShader(shader); return null }
  return shader
}

function unavailable(): ShockwaveRenderer {
  return { available: false, clear: () => undefined, uploadSnapshot: () => false, render: () => false, resize: () => undefined, destroy: () => undefined }
}

function makeRenderer(canvas: HTMLCanvasElement): ShockwaveRenderer {
  const attrs: WebGLContextAttributes = { alpha: true, antialias: false, premultipliedAlpha: true }
  const webgl2 = canvas.getContext('webgl2', attrs)
  const gl = webgl2 ?? canvas.getContext('webgl', attrs)
  if (!gl) return unavailable()
  const context = gl
  const vertex = compile(gl, gl.VERTEX_SHADER, webgl2 ? VERTEX_300 : VERTEX)
  const fragment = compile(gl, gl.FRAGMENT_SHADER, webgl2 ? FRAGMENT_300 : SHOCKWAVE_FRAGMENT_SOURCE)
  if (!vertex || !fragment) {
    if (vertex) gl.deleteShader(vertex)
    if (fragment) gl.deleteShader(fragment)
    return unavailable()
  }
  const program = gl.createProgram()
  if (!program) { gl.deleteShader(vertex); gl.deleteShader(fragment); return unavailable() }
  gl.attachShader(program, vertex); gl.attachShader(program, fragment); gl.linkProgram(program)
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
    gl.deleteProgram(program); gl.deleteShader(vertex); gl.deleteShader(fragment)
    return unavailable()
  }
  const position = gl.getAttribLocation(program, 'aPosition')
  const buffer = gl.createBuffer(), texture = gl.createTexture()
  if (position < 0 || !buffer || !texture) {
    if (buffer) gl.deleteBuffer(buffer)
    if (texture) gl.deleteTexture(texture)
    gl.deleteProgram(program); gl.deleteShader(vertex); gl.deleteShader(fragment)
    return unavailable()
  }
  gl.bindBuffer(gl.ARRAY_BUFFER, buffer)
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW)
  gl.bindTexture(gl.TEXTURE_2D, texture)
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR)
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR)
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE)
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE)
  const uniform = (name: string) => gl.getUniformLocation(program, name)
  const uTexture = uniform('uTexture'), uResolution = uniform('uResolution')
  const uWave = uniform('uWave'), uParams = uniform('uParams'), uBandSq = uniform('uBandSq')
  const uStops = uniform('uStops[0]'), uDark = uniform('uDark'), uEnergy = uniform('uEnergy'), uAspect = uniform('uAspect')
  gl.useProgram(program)
  gl.disable(gl.BLEND)
  gl.enableVertexAttribArray(position)
  gl.vertexAttribPointer(position, 2, gl.FLOAT, false, 0, 0)
  gl.uniform1i(uTexture, 0)
  let width = canvas.width || 1, height = canvas.height || 1, hasSnapshot = false
  function clear() {
    context.clearColor(0, 0, 0, 0)
    context.clear(context.COLOR_BUFFER_BIT)
  }
  return {
    available: true,
    clear,
    uploadSnapshot(snapshot) {
      try {
        gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, texture)
        gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, 1)
        gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, 0)
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, snapshot)
        hasSnapshot = true
        return true
      } catch { hasSnapshot = false; return false }
    },
    resize(nextWidth, nextHeight) {
      width = Math.max(1, nextWidth); height = Math.max(1, nextHeight)
      gl.viewport(0, 0, canvas.width, canvas.height)
    },
    render(frame) {
      if (!hasSnapshot) return false
      try {
        clear()
        const band = SHOCKWAVE_BAND_PX * frame.scale
        const rMin = Math.max(0, frame.radius - band)
        const rMax = frame.radius + band
        const aspect = Math.max(0.001, frame.aspect)
        const farX = Math.max(frame.x, width - frame.x) * aspect
        const nearY = Math.sqrt(Math.max(0, rMin * rMin - farX * farX))
        const top = Math.max(0, Math.floor(frame.y < 0 ? frame.y + nearY : frame.y - rMax))
        const bottom = Math.min(height, Math.ceil(frame.y < 0 ? frame.y + rMax : frame.y - nearY))
        const farXBound = rMax / aspect
        const left = Math.max(0, Math.floor(frame.x - farXBound))
        const right = Math.min(width, Math.ceil(frame.x + farXBound))
        const envW = frame.dark ? 110 : 90
        gl.enable(gl.SCISSOR_TEST)
        gl.scissor(left, height - bottom, Math.max(0, right - left), Math.max(0, bottom - top))
        gl.uniform2f(uResolution, width, height)
        gl.uniform4f(uWave, frame.x, height - frame.y, frame.radius, frame.scale)
        gl.uniform4f(uParams, 1 / frame.scale, -0.5 / (envW * envW), frame.scale / width, frame.scale / height)
        gl.uniform2f(uBandSq, rMin * rMin, rMax * rMax)
        gl.uniform3fv(uStops, frame.colors)
        gl.uniform1f(uDark, frame.dark ? 1 : 0)
        gl.uniform1f(uAspect, frame.aspect)
        gl.uniform1f(uEnergy, frame.energy)
        gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4)
        return true
      } catch { return false } finally { gl.disable(gl.SCISSOR_TEST) }
    },
    destroy() {
      gl.useProgram(null)
      gl.deleteTexture(texture); gl.deleteBuffer(buffer); gl.deleteProgram(program)
      gl.deleteShader(vertex); gl.deleteShader(fragment); hasSnapshot = false
      gl.getExtension('WEBGL_lose_context')?.loseContext()
    },
  }
}

export function createShockwaveRenderer(canvas: HTMLCanvasElement): ShockwaveRenderer {
  try { return makeRenderer(canvas) } catch { return unavailable() }
}
