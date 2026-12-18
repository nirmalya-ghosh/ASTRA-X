import * as T from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import data from "./vectors.json";
export type Name = keyof typeof data;
export const names = Object.keys(data) as Name[];
type View = {
  day: number;
  target: Name;
  follow: boolean;
  reset: number;
  spin: boolean;
};
const planets: Record<Name, [string, number, number, number]> = {
  Mercury: ["mercury", 0.022, 0.03, 0.09],
  Venus: ["venus_atmosphere", 0.033, 177, 0.05],
  Earth: ["earth_daymap", 0.035, 23.4, 0.13],
  Mars: ["mars", 0.026, 25, 0.12],
  Jupiter: ["jupiter", 0.105, 3, 0.21],
  Saturn: ["saturn", 0.09, 26.7, 0.18],
  Uranus: ["uranus", 0.063, 97.8, 0.15],
  Neptune: ["neptune", 0.06, 28, 0.15],
  Ceres: ["moon", 0.011, 4, 0.19],
  Vesta: ["moon", 0.009, 27, 0.23],
  Eros: ["moon", 0.007, 89, 0.25],
};
function vector(v: number[]) {
  return new T.Vector3(v[0], v[2], -v[1]);
}
export function build(
  div: HTMLDivElement,
  view: { current: View },
  select: (n: Name) => void,
) {
  const renderer = new T.WebGLRenderer({ antialias: true, alpha: false });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 1.75));
  const canvas = renderer.domElement;
  canvas.setAttribute("aria-label", "3D planetary explorer");
  div.appendChild(canvas);
  const scene = new T.Scene(),
    camera = new T.PerspectiveCamera(40, 1, 0.0001, 230);
  scene.background = new T.Color(0x010309);
  const orbit = new OrbitControls(camera, canvas);
  orbit.enableDamping = true;
  orbit.enablePan = false;
  orbit.maxDistance = 100;
  const textures = new Map<string, T.Texture>();
  function texture(key: string) {
    if (!textures.has(key)) {
      const tex = new T.TextureLoader().load(
        "/planets/" + key + (key === "saturn_ring_alpha" ? ".png" : ".jpg"),
      );
      tex.colorSpace = T.SRGBColorSpace;
      tex.anisotropy = Math.min(4, renderer.capabilities.getMaxAnisotropy());
      textures.set(key, tex);
    }
    return textures.get(key)!;
  }
  const sphere = new T.SphereGeometry(1, 96, 64);
  const sun = new T.Mesh(
    sphere,
    new T.MeshBasicMaterial({
      map: texture("sun"),
      color: new T.Color(2.8, 2.1, 1.4),
    }),
  );
  sun.scale.setScalar(0.12);
  scene.add(sun);
  const light = new T.PointLight(0xfff7ea, 4.7, 0, 0);
  scene.add(light, new T.HemisphereLight(0xd4e4ff, 0x7782aa, 0.32));
  const glow = new T.Sprite(
    new T.SpriteMaterial({
      map: radial(),
      transparent: true,
      depthWrite: false,
      blending: T.AdditiveBlending,
    }),
  );
  glow.scale.setScalar(0.94);
  scene.add(glow);
  function radial() {
    const c = document.createElement("canvas");
    c.width = c.height = 256;
    const ctx = c.getContext("2d")!,
      g = ctx.createRadialGradient(128, 128, 0, 128, 128, 128);
    g.addColorStop(0, "#fffbd4");
    g.addColorStop(0.24, "#ffa546ac");
    g.addColorStop(0.44, "#ff75282a");
    g.addColorStop(1, "#ff592000");
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, 256, 256);
    return new T.CanvasTexture(c);
  }
  const stars = new T.BufferGeometry(),
    positions = [],
    colors = [];
  let seed = 32;
  const random = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  for (let i = 0; i < 8200; i++) {
    const v = new T.Vector3().setFromSphericalCoords(
      95,
      Math.acos(random() * 2 - 1),
      random() * Math.PI * 2,
    );
    positions.push(...v.toArray());
    const l = 0.04 + Math.pow(random(), 5) * 0.96;
    colors.push(l * 0.84, l * 0.92, l);
  }
  stars.setAttribute("position", new T.Float32BufferAttribute(positions, 3));
  stars.setAttribute("color", new T.Float32BufferAttribute(colors, 3));
  scene.add(
    new T.Points(
      stars,
      new T.PointsMaterial({
        size: 1.4,
        vertexColors: true,
        sizeAttenuation: false,
      }),
    ),
  );
  const objects = names.map((name) => {
    const [key, radius, tilt, spin] = planets[name];
    const group = new T.Group();
    group.rotation.z = T.MathUtils.degToRad(tilt);
    group.scale.setScalar(radius);
    scene.add(group);
    const surface = new T.MeshStandardMaterial({
      map: texture(key),
      roughness: 1,
    });
    const globe = new T.Mesh(sphere, surface);
    group.add(globe);
    if (key === "moon") {
      globe.scale.set(name === "Eros" ? 1.65 : 1, 0.83, 0.91);
      surface.bumpMap = surface.map;
      surface.bumpScale = 0.04;
    }
    if (name === "Jupiter" || name === "Saturn") globe.scale.y = 0.93;
    if (name === "Saturn") {
      const ring = new T.RingGeometry(1.11, 2.35, 256, 4),
        p = ring.attributes.position;
      for (let i = 0; i < p.count; i++)
        ring.attributes.uv.setXY(
          i,
          (Math.hypot(p.getX(i), p.getY(i)) - 1.11) / 1.24,
          0.5,
        );
      const rings = new T.Mesh(
        ring,
        new T.MeshBasicMaterial({
          map: texture("saturn_ring_alpha"),
          color: new T.Color(1.6, 1.6, 1.55),
          side: T.DoubleSide,
          transparent: true,
          depthWrite: false,
        }),
      );
      rings.rotation.x = Math.PI / 2;
      group.add(rings);
    }
    let clouds: T.Mesh | undefined;
    if (name === "Earth") {
      clouds = new T.Mesh(
        sphere,
        new T.MeshLambertMaterial({
          alphaMap: texture("earth_clouds"),
          transparent: true,
          depthWrite: false,
          opacity: 0.82,
        }),
      );
      clouds.scale.setScalar(1.009);
      group.add(clouds);
      surface.emissiveMap = texture("earth_nightmap");
      surface.emissive.set(0xffffff);
      surface.onBeforeCompile = (shader) => {
        shader.fragmentShader = shader.fragmentShader.replace(
          "#include <emissivemap_fragment>",
          "#include <emissivemap_fragment>\n totalEmissiveRadiance *= 1.0 - smoothstep(-0.3,0.12,dot(normal,normalize(pointLights[0].position-vViewPosition*(-1.0))));",
        );
      };
    }
    if (["Earth", "Venus", "Neptune", "Uranus", "Mars"].includes(name)) {
      const air = new T.Mesh(
        sphere,
        new T.ShaderMaterial({
          transparent: true,
          depthWrite: false,
          blending: T.AdditiveBlending,
          uniforms: {
            tint: {
              value: new T.Color(
                name === "Mars" || name === "Venus" ? 0xe98d50 : 0x429cff,
              ),
            },
          },
          vertexShader:
            "varying float edge; void main(){vec4 pos=modelViewMatrix*vec4(position,1.);edge=pow(1.-max(0.,dot(normalize(normalMatrix*normal),normalize(-pos.xyz))),3.);gl_Position=projectionMatrix*pos;}",
          fragmentShader:
            "uniform vec3 tint;varying float edge;void main(){gl_FragColor=vec4(tint,edge*.74);}",
        }),
      );
      air.scale.setScalar(1.017);
      group.add(air);
    }
    const points = data[name].positions.map(vector);
    const line = new T.Line(
      new T.BufferGeometry().setFromPoints(points),
      new T.LineBasicMaterial({ transparent: true, opacity: 0.55 }),
    );
    scene.add(line);
    return { group, globe, clouds, spin, name, radius, line, points };
  });
  let previous = "",
    last = 0;
  const resize = new ResizeObserver(() => {
    const w = div.clientWidth,
      h = div.clientHeight;
    if (!w || !h) return;
    renderer.setSize(w, h);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    previous = "";
  });
  resize.observe(div);
  const center = new T.Vector3(),
    offset = new T.Vector3();
  renderer.setAnimationLoop((ms) => {
    const dt = Math.min(0.06, (ms - last) / 1000);
    last = ms;
    const { target, day, follow, reset, spin } = view.current;
    const i = Math.min(72, Math.floor(day)),
      selected = objects.find((o) => o.name === target)!;
    for (const o of objects) {
      o.group.position.lerpVectors(o.points[i], o.points[i + 1], day - i);
      if (spin) {
        o.globe.rotation.y += dt * o.spin;
        if (o.clouds) o.clouds.rotation.y += dt * 0.155;
      }
      o.line.visible = !follow;
      o.line.material.color.set(o.name === target ? 0x57eadb : 0x637da0);
    }
    center.set(0, 0, 0);
    if (follow) center.copy(selected.group.position);
    const key = target + follow + reset;
    if (previous !== key) {
      previous = key;
      orbit.minDistance = follow ? selected.radius * 1.25 : 0.22;
      if (follow) {
        const towards = center.clone().normalize().negate();
        offset.copy(towards).applyAxisAngle(new T.Vector3(0, 1, 0), 1.03);
        offset.y += 0.32;
        if (
          target === "Saturn" &&
          Math.abs(
            offset
              .clone()
              .normalize()
              .dot(
                new T.Vector3(0, 1, 0).applyQuaternion(
                  selected.group.quaternion,
                ),
              ),
          ) < 0.24
        )
          offset.y = -0.56;
        offset
          .normalize()
          .multiplyScalar(
            selected.radius *
              (target === "Saturn" ? 7.6 : target === "Eros" ? 6.2 : 4.1) *
              Math.max(1, (target === "Saturn" ? 2 : 1.15) / camera.aspect),
          );
      } else {
        offset
          .set(0.35, 0.72, 1)
          .normalize()
          .multiplyScalar(
            Math.max(5.8, selected.group.position.length() * 3.3) /
              Math.min(1, camera.aspect),
          );
      }
      camera.position.copy(center).add(offset);
    } else camera.position.add(offset.subVectors(center, orbit.target));
    orbit.target.copy(center);
    orbit.update();
    renderer.render(scene, camera);
  });
  const down = new T.Vector2();
  canvas.onpointerdown = (e) => down.set(e.clientX, e.clientY);
  canvas.onpointerup = (e) => {
    if (
      view.current.follow ||
      Math.hypot(e.clientX - down.x, e.clientY - down.y) > 5
    )
      return;
    const r = canvas.getBoundingClientRect(),
      ray = new T.Raycaster();
    ray.setFromCamera(
      new T.Vector2(
        (2 * (e.clientX - r.left)) / r.width - 1,
        1 - (2 * (e.clientY - r.top)) / r.height,
      ),
      camera,
    );
    const hit = ray.intersectObjects(objects.map((o) => o.globe))[0];
    const obj = objects.find((o) => o.globe === hit?.object);
    if (obj) select(obj.name);
  };
  return () => {
    renderer.setAnimationLoop(null);
    resize.disconnect();
    orbit.dispose();
    scene.traverse((o) => {
      if (o instanceof T.Mesh || o instanceof T.Line || o instanceof T.Points) {
        o.geometry.dispose();
        o.material.dispose();
      }
    });
    textures.forEach((t) => t.dispose());
    glow.material.map?.dispose();
    glow.material.dispose();
    renderer.dispose();
    canvas.remove();
  };
}
