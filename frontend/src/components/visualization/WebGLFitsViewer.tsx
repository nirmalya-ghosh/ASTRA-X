"use client";
import { useEffect, useRef, useState } from "react";
import * as T from "three";

type Props = {
  imageUrl: string;
  className?: string;
  alt?: string;
  x?: number;
  y?: number;
};
type Plane = {
  pixels: Float32Array;
  width: number;
  height: number;
  url: string;
};
export function WebGLFitsViewer({
  imageUrl,
  className,
  alt = "FITS image",
  x = -100,
  y = -100,
}: Props) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [plane, setPlane] = useState<Plane>();
  const [error, fail] = useState("");
  const [contrast, adjust] = useState(1);
  const [offset, shift] = useState(0);
  const [stretch, choose] = useState("linear");
  const [zoom, scale] = useState(1);
  const [pixel, inspect] = useState("");
  const draw = useRef<((a: number, b: number, c: string) => void) | null>(null);
  useEffect(() => {
    const abort = new AbortController();
    const url = new URL(imageUrl, location.href);
    url.searchParams.set("raw", "true");
    fetch(url, { credentials: "include", signal: abort.signal })
      .then(async (r) => {
        if (!r.ok) throw Error("Frame unavailable");
        const data = await r.arrayBuffer();
        const [width, height, lo, hi] = new Float32Array(data, 0, 4);
        const pixels = new Float32Array(data, 16);
        if (pixels.length !== width * height)
          throw Error("Invalid frame dimensions");
        if (abort.signal.aborted) return;
        const renderer = new T.WebGLRenderer({
          canvas: canvas.current!,
          preserveDrawingBuffer: true,
        });
        if (Math.max(width, height) > renderer.capabilities.maxTextureSize) {
          renderer.dispose();
          throw Error("Frame exceeds GPU limits");
        }
        renderer.setSize(width, height, false);
        const texture = new T.DataTexture(
          pixels,
          width,
          height,
          T.RedFormat,
          T.FloatType,
        );
        texture.needsUpdate = true;
        const uniforms = {
          image: { value: texture },
          lo: { value: lo },
          span: { value: Math.max(hi - lo, 1e-8) },
          gain: { value: 1 },
          bias: { value: 0 },
          mode: { value: 0 },
          marker: { value: new T.Vector2(x + 0.5, y + 0.5) },
          size: { value: new T.Vector2(width, height) },
        };
        const material = new T.ShaderMaterial({
          uniforms,
          vertexShader:
            "varying vec2 p; void main(){p=vec2(uv.x,1.-uv.y);gl_Position=vec4(position.xy,0.,1.);}",
          fragmentShader: `
 varying vec2 p;uniform sampler2D image;uniform float lo,span,gain,bias,mode;uniform vec2 marker,size;
 void main(){
 float v=clamp(((texture2D(image,p).r-lo)/span-.5)*gain+.5+bias,0.,1.);
 if(mode==1.) v=log(1.+50.*v)/log(51.);
 if(mode==2.) v=asinh(15.*v)/asinh(15.);
 float d=length(p*size-marker);
 gl_FragColor=vec4(abs(d-8.)<1.?vec3(.12,1.,.85):vec3(v),1.);
 }`,
        });
        const geometry = new T.PlaneGeometry(2, 2);
        const scene = new T.Scene();
        scene.add(new T.Mesh(geometry, material));
        const camera = new T.Camera();
        draw.current = (a, b, c) => {
          uniforms.gain.value = a;
          uniforms.bias.value = b;
          uniforms.mode.value = ["linear", "log", "asinh"].indexOf(c);
          renderer.render(scene, camera);
        };
        abort.signal.addEventListener("abort", () => {
          draw.current = null;
          geometry.dispose();
          material.dispose();
          texture.dispose();
          renderer.dispose();
        });
        fail("");
        setPlane({ pixels, width, height, url: imageUrl });
      })
      .catch(() => {
        if (!abort.signal.aborted) fail(imageUrl);
      });
    return () => abort.abort();
  }, [imageUrl, x, y]);
  useEffect(() => {
    draw.current?.(contrast, offset, stretch);
  }, [contrast, offset, stretch, plane]);
  return (
    <div className={"flex flex-col gap-2 p-3 " + className}>
      <div className="flex flex-wrap gap-3 text-xs items-center">
        <select
          aria-label="Stretch"
          value={stretch}
          onChange={(e) => choose(e.target.value)}
        >
          {["linear", "log", "asinh"].map((m) => (
            <option key={m}>{m}</option>
          ))}
        </select>
        <label>
          Gain{" "}
          <input
            type="range"
            className="w-16"
            min=".1"
            max="4"
            step=".1"
            value={contrast}
            onChange={(e) => adjust(+e.target.value)}
          />
        </label>
        <label>
          Bias{" "}
          <input
            type="range"
            className="w-16"
            min="-.5"
            max=".5"
            step=".01"
            value={offset}
            onChange={(e) => shift(+e.target.value)}
          />
        </label>
        <button onClick={() => scale(zoom === 4 ? 1 : zoom * 2)}>
          {zoom}×
        </button>
        <button
          disabled={plane?.url !== imageUrl || error === imageUrl}
          onClick={() => {
            const a = document.createElement("a");
            a.href = canvas.current!.toDataURL();
            a.download = "observation.png";
            a.click();
          }}
        >
          Save PNG
        </button>
      </div>
      <div className="min-h-0 flex-1 overflow-auto bg-black">
        {error === imageUrl && (
          <a href={imageUrl}>WebGL preview unavailable · Open server preview</a>
        )}
        <canvas
          aria-label={alt}
          ref={canvas}
          style={{
            display:
              plane?.url === imageUrl && error !== imageUrl ? "block" : "none",
            width: zoom * 100 + "%",
            height: zoom * 100 + "%",
            objectFit: "contain",
          }}
          onPointerMove={(e) => {
            if (!plane) return;
            const r = e.currentTarget.getBoundingClientRect(),
              s = Math.min(r.width / plane.width, r.height / plane.height);
            const u = Math.floor(
                (e.clientX - r.left - r.width / 2) / s + plane.width / 2,
              ),
              v = Math.floor(
                (e.clientY - r.top - r.height / 2) / s + plane.height / 2,
              );
            inspect(
              u >= 0 && u < plane.width && v >= 0 && v < plane.height
                ? "(" +
                    u +
                    ", " +
                    v +
                    ") · " +
                    plane.pixels[v * plane.width + u].toPrecision(6)
                : "",
            );
          }}
        />
      </div>
      <output className="font-mono text-xs h-5">
        {plane?.url === imageUrl ? pixel : ""}
      </output>
    </div>
  );
}
