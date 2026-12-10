import React from 'react';
import {Composition} from 'remotion';
import {Promo} from './Promo';
export const Root: React.FC = () => (
  <Composition id="Promo" component={Promo} durationInFrames={900} fps={30} width={1920} height={1080} defaultProps={{audio: 'audio/final_mix.wav'}} />
);
