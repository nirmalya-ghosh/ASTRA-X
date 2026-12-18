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
  lo: number;
  hi: number;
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
  const [apertureOn, setApertureOn] = useState(true);
  const [pixel, inspect] = useState("");
  const draw = useRef<((a: number, b: number, c: string, ap: boolean) => void) | null>(null);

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

        // Compute percentile bounds for ZScale/hist stretch
        const step = Math.max(1, Math.floor(pixels.length / 4096));
        const sample: number[] = [];
        for (let i = 0; i < pixels.length; i += step) {
          if (Number.isFinite(pixels[i])) sample.push(pixels[i]);
        }
        sample.sort((a, b) => a - b);
        const zLo = sample.length ? sample[Math.floor(sample.length * 0.02)] : lo;
        const zHi = sample.length ? sample[Math.floor(sample.length * 0.992)] : hi;

        const uniforms = {
          image: { value: texture },
          lo: { value: lo },
          span: { value: Math.max(hi - lo, 1e-8) },
          zLo: { value: zLo },
          zSpan: { value: Math.max(zHi - zLo, 1e-8) },
          gain: { value: 1 },
          bias: { value: 0 },
          mode: { value: 0 },
          showAperture: { value: 1 },
          marker: { value: new T.Vector2(x + 0.5, y + 0.5) },
          size: { value: new T.Vector2(width, height) },
        };
        const material = new T.ShaderMaterial({
          uniforms,
          vertexShader:
            "varying vec2 p; void main(){p=vec2(uv.x,1.-uv.y);gl_Position=vec4(position.xy,0.,1.);}",
          fragmentShader: `
 varying vec2 p;uniform sampler2D image;uniform float lo,span,zLo,zSpan,gain,bias,mode,showAperture;uniform vec2 marker,size;
 void main(){
 float raw=texture2D(image,p).r;
 float baseLo=(mode==3.)?zLo:lo;
 float baseSpan=(mode==3.)?zSpan:span;
 float v=clamp(((raw-baseLo)/baseSpan-.5)*gain+.5+bias,0.,1.);
 if(mode==1.) v=log(1.+50.*v)/log(51.);
 if(mode==2.) v=asinh(15.*v)/asinh(15.);
 if(mode==3.) v=pow(v,0.65);
 float d=length(p*size-marker);
 vec3 col=vec3(v);
 if(abs(d-8.)<1.) col=vec3(.12,1.,.85);
 if(showAperture>0.5 && (abs(d-5.)<0.6 || abs(d-13.)<0.6)) col=mix(col,vec3(0.96,0.65,0.14),0.85);
 gl_FragColor=vec4(col,1.);
 }`,
        });
        const geometry = new T.PlaneGeometry(2, 2);
        const scene = new T.Scene();
        scene.add(new T.Mesh(geometry, material));
        const camera = new T.Camera();
        draw.current = (a, b, c, ap) => {
          uniforms.gain.value = a;
          uniforms.bias.value = b;
          uniforms.mode.value = ["linear", "log", "asinh", "zscale"].indexOf(c);
          uniforms.showAperture.value = ap ? 1 : 0;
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
        setPlane({ pixels, width, height, lo, hi, url: imageUrl });
      })
      .catch(() => {
        if (!abort.signal.aborted) fail(imageUrl);
      });
    return () => abort.abort();
  }, [imageUrl, x, y]);

  useEffect(() => {
    draw.current?.(contrast, offset, stretch, apertureOn);
  }, [contrast, offset, stretch, apertureOn, plane]);

  return (
    <div className={"flex flex-col gap-2 p-3 " + className}>
      <div className="flex flex-wrap gap-3 text-xs items-center">
        <select
          aria-label="Stretch"
          value={stretch}
          onChange={(e) => choose(e.target.value)}
        >
          {["linear", "log", "asinh", "zscale"].map((m) => (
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
        <button onClick={() => setApertureOn((v) => !v)}>
          {apertureOn ? "Hide annulus" : "Show annulus"}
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
            if (u >= 0 && u < plane.width && v >= 0 && v < plane.height) {
              const val = plane.pixels[v * plane.width + u];
              // Compute 3px local aperture sum around pointer
              let apSum = 0;
              let cnt = 0;
              for (let dy = -2; dy <= 2; dy++) {
                for (let dx = -2; dx <= 2; dx++) {
                  const px = u + dx, py = v + dy;
                  if (px >= 0 && px < plane.width && py >= 0 && py < plane.height && dx * dx + dy * dy <= 5) {
                    apSum += plane.pixels[py * plane.width + px];
                    cnt++;
                  }
                }
              }
              inspect(
                `(${u}, ${v}) · ${val.toPrecision(6)} · 5px ap ${(apSum / Math.max(1, cnt)).toPrecision(5)}`,
              );
            } else {
              inspect("");
            }
          }}
        />
      </div>
      <output className="font-mono text-xs h-5">
        {plane?.url === imageUrl ? pixel : ""}
      </output>
    </div>
  );
}
