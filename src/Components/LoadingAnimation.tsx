import * as React from "react";
import "./LoadingAnimation.css";

export function LoadingAnimation() {
  return (
    <div className="loading-animation" aria-hidden="true">
      <div className="hex"></div>
      <div className="hex"></div>
      <div className="hex"></div>
      <br />
      <div className="hex"></div>
      <div className="hex"></div>
      <div className="hex"></div>
      <div className="hex"></div>
      <br />
      <div className="hex"></div>
      <div className="hex"></div>
      <div className="spacer"></div>
      <div className="hex"></div>
      <div className="hex"></div>
      <br />
      <div className="hex"></div>
      <div className="hex"></div>
      <div className="hex"></div>
      <div className="hex"></div>
      <br />
      <div className="hex"></div>
      <div className="hex"></div>
      <div className="hex"></div>
    </div>
  );
}
