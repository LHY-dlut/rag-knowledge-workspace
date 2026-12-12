<script setup>
// Keep the shoreline and its reflection aligned at every viewport size.
import { useId } from 'vue'

const uid = useId()
const paint = name => 'url(#' + uid + name + ')'
let seed = 407
function random() {
  seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0
  return seed / 4294967296
}
function ridge(points) {
  const coords = [points[0]]
  function between([x,y], [a,b]) {
    if (a - x < 3) { coords.push([a,b]); return }
    const mid = [(x+a)/2, (y+b)/2 + (random()-.5) * Math.pow(a-x,.72) * 1.65]
    between([x,y], mid)
    between(mid, [a,b])
  }
  points.slice(1).forEach((point, i) => between(points[i], point))
  return 'M' + coords.map(([x,y]) => Math.round(x)+','+Math.round(y)).join('L')
}
const peaks = [
  [[-10,316],[95,249],[139,265],[193,232],[217,244],[270,218],[295,239],[311,233],[399,325],[449,314],[478,331],[582,264],[672,301],[740,227],[788,214],[870,152]],
  [[-10,262],[47,286],[148,381],[225,345],[253,319],[272,323],[307,286],[326,279],[346,296],[372,275],[404,308],[467,342],[495,336],[518,360],[615,311],[679,357],[780,266],[870,246]],
  [[-10,315],[78,339],[158,391],[220,384],[314,435],[454,380],[502,395],[587,371],[633,315],[676,300],[696,268],[719,274],[744,247],[752,230],[766,239],[792,188],[815,205],[850,170],[870,199]],
  [[-10,210],[62,245],[107,273],[183,384],[208,380],[265,420],[317,432],[422,474],[482,466],[530,483],[646,419],[723,436],[813,350],[870,320]],
  [[-10,389],[56,398],[93,438],[126,423],[234,478],[271,466],[338,481],[382,508],[449,513],[494,501],[593,482],[641,450],[684,444],[738,368],[791,390],[870,309]],
  [[-10,300],[34,352],[74,363],[115,410],[132,405],[160,444],[183,448],[224,500],[301,524],[323,535],[410,540],[490,541],[625,523],[690,500],[724,478],[770,474],[869,416]]
]
const palette = [
  ['#b4c5e9','#f5f7ff'], ['#8ca4d9','#e8effb'], ['#607fc4','#ecf2fc'],
  ['#375da5','#d2e1f7'], ['#284990','#afc4ec'], ['#102d6b','#7c9bd7']
]
const layers = peaks.map((p,i) => ({ outline:ridge(p), colors:palette[i] }))
const lake = Array.from({length:124}, () => {
  const t = random()
  return { x:random()*900-40, y:542+t*238, w:10+random()*(28+t*102), opacity:.11+random()*.46 }
})
const forest = (n, side) => Array.from({length:n}, () => {
  const u = random()
  const x = side === 'left' ? u*286 : 860-u*247
  const h = (6+random()*28)*(1.35-u)
  const y = (side === 'left' ? 524 : 516) - (1-u)**1.6 * (side === 'left' ? 95 : 75)
  return 'M'+x+','+y+'l'+(-h*.18)+',0 '+h*.18+','+(-h)+' '+h*.18+','+h+'Z'
}).join('')
const pines = forest(100, 'left') + forest(90, 'right')
const shore = ridge([[-10,417],[47,449],[91,479],[159,494],[254,524],[290,528],[358,541],[558,541],[631,520],[693,510],[760,483],[814,470],[870,429]])
const near = ridge([[-10,568],[41,585],[79,637],[107,641],[180,686],[311,731],[360,738],[500,798],[670,740],[705,722],[783,703],[870,620]])
</script>

<template>
  <svg class="ink-landscape" viewBox="0 0 860 780" preserveAspectRatio="xMidYMid slice" aria-hidden="true" focusable="false">
    <defs>
      <linearGradient :id="uid+'sky'" x1="0" x2="0" y1="0" y2="1">
        <stop stop-color="#edf2ff" stop-opacity="0"/><stop offset=".34" stop-color="#f3f4ff"/>
        <stop offset=".62" stop-color="#ffefe1"/><stop offset="1" stop-color="#b2c9ea"/>
      </linearGradient>
      <linearGradient :id="uid+'water'" x2="0" y2="1">
        <stop stop-color="#f6f7ff"/><stop offset=".6" stop-color="#afc6ed"/><stop offset="1" stop-color="#6e8bd2"/>
      </linearGradient>
      <linearGradient :id="uid+'sun'" x2="0" y2="1">
        <stop stop-color="#ffac83"/><stop offset="1" stop-color="#ffdec7"/>
      </linearGradient>
      <linearGradient v-for="(l,i) in layers" :id="uid+'mount'+i" :key="i" x2="0" y2="1">
        <stop :stop-color="l.colors[0]"/><stop offset=".92" :stop-color="l.colors[1]"/>
      </linearGradient>
      <linearGradient :id="uid+'near'" x2="0.2" y2="1">
        <stop stop-color="#3c60a9"/><stop offset="1" stop-color="#142654"/>
      </linearGradient>
      <filter :id="uid+'paper'" width="100%" height="100%" x="0" y="0">
        <feTurbulence type="fractalNoise" baseFrequency=".57" numOctaves="3" stitchTiles="stitch"/>
        <feColorMatrix type="saturate" values="0"/>
      </filter>
      <path :id="uid+'bird'" d="M-19 -3Q-8 -5 0 1Q6 -9 18 -11Q7 -7 1 4Q-9 -1 -19 -3Z"/>
    </defs>
    <rect width="860" height="780" :fill="paint('sky')"/>
    <circle cx="604" cy="244" r="83" :fill="paint('sun')"/>
    <g fill="none" stroke="#eb9f7b" stroke-opacity=".4">
      <circle cx="604" cy="244" r="96"/>
      <circle cx="604" cy="244" r="101" stroke-dasharray="1 6"/>
    </g>
    <g fill="#fff" opacity=".8">
      <path d="M479 253q72-11 193-2l88 1q-123 6-281 1M444 275q116-7 263-1l-30 3z"/>
    </g>
    <g class="birds" fill="#283e76">
      <use v-for="(t,i) in ['translate(337 152) scale(.6)','translate(392 166) rotate(17) scale(.74)','translate(433 121) scale(.96)','translate(480 151) scale(.47)','translate(463 187) scale(.33)']"
           :key="i" :href="'#'+uid+'bird'" :transform="t"/>
    </g>
    <g v-for="(l,i) in layers" :key="i">
      <path :d="l.outline+'V548H-10Z'" :fill="paint('mount'+i)"/>
      <path :d="l.outline" fill="none" :stroke="l.colors[0]" stroke-opacity=".32" stroke-width="1.6"/>
    </g>
    <path :d="shore+'V546H-10Z'" :fill="paint('near')"/>
    <path :d="pines" fill="#284986" opacity=".78"/>
    <rect y="540" width="860" height="240" :fill="paint('water')"/>
    <path :d="shore+'V543H-10Z'" transform="translate(0 1080) scale(1 -1)" fill="#4568a8" opacity=".22"/>
    <g stroke="#fff" stroke-width="1.6" stroke-linecap="round">
      <line v-for="(s,i) in lake" :key="i" :x1="s.x" :x2="s.x+s.w" :y1="s.y" :y2="s.y" :opacity="s.opacity"/>
    </g>
    <g transform="translate(490 612)">
      <g fill="#294579" opacity=".24">
        <path d="M-52 4H34L9 10h-40ZM-22 13h42l-22 4zM-19 19h28l-6 4zM-10 27l19-1-14 4z"/>
      </g>
      <path d="M-60-10 Q-12 1 49-12L30 0Q0 6-43 0Z" fill="#172f66"/>
      <path d="M-2-98V-4" stroke="#24345a" stroke-width="2.5"/>
      <path d="M-7-91Q-25-67-41-17L-7-11Z" fill="#fffcf1" stroke="#eee5df"/>
      <path d="M2-81Q25-57 32-22L3-15Z" fill="#ffaf80"/>
      <path d="M-2-97L18-91L-2-87Z" fill="#c85f4e"/>
      <path d="M-41-17L-7-91M32-22L2-81" fill="none" stroke="#a37d69" stroke-opacity=".5" stroke-width="1.2"/>
    </g>
    <path :d="near+'V805H-10Z'" :fill="paint('near')"/>
    <rect width="860" height="780" :filter="paint('paper')" opacity=".135" style="mix-blend-mode:multiply"/>
  </svg>
</template>
