import { useEffect, useRef, useState } from "react";
import * as THREE from "three";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

export type NetworkNode3D = {
  id: string;
  label: string;
  role: "gateway" | "switch" | "server" | "endpoint";
  status: "ok" | "warn" | "error";
};

type Props = {
  nodes: NetworkNode3D[];
  title?: string;
  subtitle?: string;
  height?: number;
};

export function NetworkScene3D({
  nodes,
  title = "Live 3D Local Network Topology",
  subtitle = "Drag to orbit · Emerald = Healthy · Red = Needs Attention",
  height = 290,
}: Props) {
  const mountRef = useRef<HTMLDivElement | null>(null);
  const [autoRotate, setAutoRotate] = useState(true);
  const [webglReady, setWebglReady] = useState(true);
  const autoRotateRef = useRef(true);
  autoRotateRef.current = autoRotate;

  const healthyCount = nodes.filter((n) => n.status === "ok").length;
  const issueCount = nodes.filter((n) => n.status !== "ok").length;

  useEffect(() => {
    const container = mountRef.current;
    if (!container) return;
    if (typeof navigator !== "undefined" && navigator.userAgent.includes("jsdom")) {
      setWebglReady(false);
      return;
    }

    let renderer: THREE.WebGLRenderer | null = null;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    } catch {
      setWebglReady(false);
      return;
    }

    const width = container.clientWidth || 640;
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(width, height);
    container.innerHTML = "";
    container.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(45, width / height, 0.1, 100);
    camera.position.set(0, 5.2, 11.5);
    camera.lookAt(0, 0, 0);

    // Lighting
    scene.add(new THREE.AmbientLight(0x94a3b8, 1.1));
    const keyLight = new THREE.PointLight(0x38bdf8, 2.8, 30);
    keyLight.position.set(5, 8, 6);
    scene.add(keyLight);
    const rimLight = new THREE.PointLight(0x34d399, 1.6, 25);
    rimLight.position.set(-6, -3, -5);
    scene.add(rimLight);

    // Subtle ground grid ring
    const grid = new THREE.PolarGridHelper(6.8, 12, 4, 64, 0x1e3340, 0x132530);
    grid.position.y = -1.6;
    scene.add(grid);

    const rootGroup = new THREE.Group();
    scene.add(rootGroup);

    // Central Gateway / Core Node
    const coreGeo = new THREE.OctahedronGeometry(0.95, 1);
    const coreMat = new THREE.MeshStandardMaterial({
      color: 0x38bdf8,
      emissive: 0x0284c7,
      emissiveIntensity: 0.65,
      metalness: 0.35,
      roughness: 0.25,
    });
    const coreMesh = new THREE.Mesh(coreGeo, coreMat);
    rootGroup.add(coreMesh);

    const haloGeo = new THREE.TorusGeometry(1.55, 0.03, 12, 64);
    const haloMat = new THREE.MeshBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.5 });
    const halo = new THREE.Mesh(haloGeo, haloMat);
    halo.rotation.x = Math.PI / 2.4;
    rootGroup.add(halo);

    // Build inner (switches/servers) and outer (endpoints) rings
    const effectiveNodes: NetworkNode3D[] =
      nodes.length > 0
        ? nodes.slice(0, 28)
        : [
            { id: "dc", label: "Primary DC", role: "server", status: "ok" },
            { id: "sw1", label: "Core Switch", role: "switch", status: "ok" },
            { id: "nas", label: "NAS Storage", role: "server", status: "ok" },
            { id: "ep1", label: "Clinic PC 1", role: "endpoint", status: "ok" },
            { id: "ep2", label: "ER PC 2", role: "endpoint", status: "ok" },
            { id: "ep3", label: "Lab PC 3", role: "endpoint", status: "ok" },
          ];

    const packets: { mesh: THREE.Mesh; target: THREE.Vector3; speed: number; t: number }[] = [];
    const packetGeo = new THREE.SphereGeometry(0.08, 8, 8);

    effectiveNodes.forEach((node, idx) => {
      const isInfra = node.role === "switch" || node.role === "server" || node.role === "gateway";
      const radius = isInfra ? 3.2 : 5.4;
      const angle = (idx / effectiveNodes.length) * Math.PI * 2;
      const y = isInfra ? 0.45 : -0.35 + ((idx % 3) - 1) * 0.45;
      const pos = new THREE.Vector3(Math.cos(angle) * radius, y, Math.sin(angle) * radius);

      const colorHex =
        node.status === "error" ? 0xf87171 : node.status === "warn" ? 0xfbbf24 : 0x34d399;

      const geo = isInfra
        ? new THREE.BoxGeometry(0.55, 0.35, 0.55)
        : new THREE.IcosahedronGeometry(0.28, 0);
      const mat = new THREE.MeshStandardMaterial({
        color: colorHex,
        emissive: colorHex,
        emissiveIntensity: node.status === "error" ? 0.75 : 0.35,
        metalness: 0.3,
        roughness: 0.35,
      });
      const mesh = new THREE.Mesh(geo, mat);
      mesh.position.copy(pos);
      rootGroup.add(mesh);

      // Link line to core
      const lineGeo = new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(0, 0, 0), pos]);
      const lineMat = new THREE.LineBasicMaterial({
        color: colorHex,
        transparent: true,
        opacity: node.status === "error" ? 0.65 : 0.28,
      });
      rootGroup.add(new THREE.Line(lineGeo, lineMat));

      // Animated data packet traveling along link
      const pMat = new THREE.MeshBasicMaterial({ color: colorHex });
      const pMesh = new THREE.Mesh(packetGeo, pMat);
      rootGroup.add(pMesh);
      packets.push({
        mesh: pMesh,
        target: pos,
        speed: 0.004 + (idx % 5) * 0.0015,
        t: (idx * 0.19) % 1,
      });
    });

    // Pointer drag-to-orbit
    let dragging = false;
    let prevX = 0;
    let prevY = 0;
    const onDown = (e: PointerEvent) => {
      dragging = true;
      prevX = e.clientX;
      prevY = e.clientY;
    };
    const onMove = (e: PointerEvent) => {
      if (!dragging) return;
      rootGroup.rotation.y += (e.clientX - prevX) * 0.008;
      rootGroup.rotation.x = Math.max(
        -0.6,
        Math.min(0.7, rootGroup.rotation.x + (e.clientY - prevY) * 0.006),
      );
      prevX = e.clientX;
      prevY = e.clientY;
    };
    const onUp = () => {
      dragging = false;
    };
    const dom = renderer.domElement;
    dom.style.cursor = "grab";
    dom.addEventListener("pointerdown", onDown);
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);

    const onResize = () => {
      if (!container || !renderer) return;
      const w = container.clientWidth || 640;
      camera.aspect = w / height;
      camera.updateProjectionMatrix();
      renderer.setSize(w, height);
    };
    window.addEventListener("resize", onResize);

    let rafId = 0;
    const animate = () => {
      rafId = window.requestAnimationFrame(animate);
      if (autoRotateRef.current && !dragging) {
        rootGroup.rotation.y += 0.0032;
      }
      coreMesh.rotation.y -= 0.008;
      halo.rotation.z += 0.006;
      for (const p of packets) {
        p.t = (p.t + p.speed) % 1;
        p.mesh.position.lerpVectors(new THREE.Vector3(0, 0, 0), p.target, p.t);
      }
      renderer?.render(scene, camera);
    };
    animate();

    return () => {
      window.cancelAnimationFrame(rafId);
      dom.removeEventListener("pointerdown", onDown);
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("resize", onResize);
      renderer?.dispose();
    };
  }, [nodes, height]);

  return (
    <Card className="overflow-hidden mb-4">
      <CardHeader className="flex-row items-center justify-between space-y-0">
        <div>
          <CardTitle className="flex items-center gap-2">
            <span>{title}</span>
            <Badge variant="success">{healthyCount} healthy</Badge>
            {issueCount > 0 && <Badge variant="destructive">{issueCount} issue(s)</Badge>}
          </CardTitle>
          <p className="text-xs text-[var(--muted)] mt-0.5">{subtitle}</p>
        </div>
        <Button
          type="button"
          variant="outline"
          size="xs"
          onClick={() => setAutoRotate((v) => !v)}
        >
          {autoRotate ? "Pause 3D Orbit" : "Resume 3D Orbit"}
        </Button>
      </CardHeader>
      <CardContent className="p-0 relative">
        {webglReady ? (
          <div
            ref={mountRef}
            style={{ width: "100%", height }}
            aria-label="Interactive 3D network topology"
          />
        ) : (
          <div
            className="flex flex-col items-center justify-center gap-2 p-6 text-center text-xs text-[var(--muted)]"
            style={{ height: 140 }}
          >
            <strong className="text-sm text-[var(--text)]">3D Topology Engine Ready</strong>
            <span>
              Tracking {nodes.length || 6} live local network nodes ({healthyCount} healthy,{" "}
              {issueCount} needing attention).
            </span>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
