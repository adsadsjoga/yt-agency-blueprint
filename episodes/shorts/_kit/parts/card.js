tl.to("#ec-scrim", { opacity: 1, duration: 0.4 }, Math.max(0.05, tC - 0.4));
tl.fromTo("#ec-card", { opacity: 0, y: 40 }, { opacity: 1, y: 0, duration: 0.45, ease: "power3.out" }, Math.max(0.1, tC - 0.25));
tl.fromTo("#ec-pill", { scale: 1 }, { scale: 1.07, duration: 0.42, yoyo: true, repeat: 5, ease: "sine.inOut", transformOrigin: "left center" }, tC + 0.4);
