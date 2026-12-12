type Job={id:string;created:number;leased:number;state:"pending"|"running"|"done"|"error";snapshot?:any;error?:string};
let job:Job|null=null;
const recent=new Map<string,Job>();
let workerSeen=0;
let wake:(()=>void)|null=null;
const site="https://lyonbegin.github.io";
const json=(o:any,status=200)=>new Response(JSON.stringify(o),{status,headers:{"Content-Type":"application/json; charset=utf-8","Cache-Control":"no-store","Access-Control-Allow-Origin":site,"Access-Control-Allow-Methods":"GET,POST,OPTIONS","Access-Control-Allow-Headers":"Content-Type","Vary":"Origin"}});
function notify(){const cb=wake;wake=null;cb?.()}
async function authorized(r:Request){const s=r.headers.get("Authorization")||"";if(!s.startsWith("Bearer ")||!Bun.env.WORKER_TOKEN_SHA256)return false;const got=Buffer.from(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(s.slice(7)))).toString("hex");const expected=Bun.env.WORKER_TOKEN_SHA256;return got===expected}
function fixedSnapshot(s:any){if(!s||s.schema!==1||!Array.isArray(s.projects)||s.projects.length!==4)return false;const ids=s.projects.map((p:any)=>p.id).sort().join(",");return ids==="kyobo,land,place,scribd"&&Number.isFinite(Date.parse(s.sampled_at))}
Bun.serve({port:Number(Bun.env.PORT||3000),idleTimeout:30,async fetch(r){
const u=new URL(r.url);const p=u.pathname;const now=Date.now();
if(r.method==="OPTIONS")return json({});
if(p==="/health")return json({ok:true,worker_online:now-workerSeen<40000});
if(p==="/api/refresh"&&r.method==="POST"){
 if(r.headers.get("Origin")!==site)return json({error:"ORIGIN_NOT_ALLOWED"},403);
 if(job&&(["pending","running"].includes(job.state))&&now-job.created<75000)return json({request_id:job.id,state:job.state});
 if(job&&now-job.created<5000)return json({error:"REFRESH_COOLDOWN"},429);
 job={id:crypto.randomUUID(),created:now,leased:0,state:"pending"};recent.set(job.id,job);for(const [key,value] of recent){if(now-value.created>180000||recent.size>12)recent.delete(key)}notify();return json({request_id:job.id,state:job.state});
}
if(p==="/api/result"&&r.method==="GET"){
 const id=u.searchParams.get("id");const item=id?recent.get(id):null;if(!item)return json({error:"REQUEST_NOT_FOUND"},404);
 if(["pending","running"].includes(item.state)&&now-item.created>75000){item.state="error";item.error="MAC_RESPONSE_TIMEOUT"}
 return json({request_id:item.id,state:item.state,snapshot:item.snapshot,error:item.error,worker_online:now-workerSeen<40000});
}
if(!p.startsWith("/worker/")||!await authorized(r))return json({error:"UNAUTHORIZED"},401);
workerSeen=now;
if(p==="/worker/poll"&&r.method==="GET"){
 const available=()=>job&&(job.state==="pending"||(job.state==="running"&&Date.now()-job.leased>55000))&&Date.now()-job.created<75000;
 if(!available())await new Promise<void>(resolve=>{let timer:any;const done=()=>{clearTimeout(timer);if(wake===done)wake=null;resolve()};wake=done;timer=setTimeout(done,15000)});
 if(available()&&job){job.state="running";job.leased=Date.now();return json({request_id:job.id})}
 return json({request_id:null});
}
if(p==="/worker/submit"&&r.method==="POST"){
 let b:any;try{const raw=await r.text();if(raw.length>150000)return json({error:"TOO_LARGE"},413);b=JSON.parse(raw)}catch{return json({error:"BAD_JSON"},400)}
 if(!job||b.request_id!==job.id||!["pending","running"].includes(job.state))return json({error:"REQUEST_NOT_FOUND"},404);
 if(b.error){job.state="error";job.error="MAC_STATUS_QUERY_FAILED";return json({ok:true})}
 if(!fixedSnapshot(b.snapshot)||Date.parse(b.snapshot.sampled_at)<job.created-3000)return json({error:"INVALID_OR_STALE_SNAPSHOT"},400);
 job.snapshot=b.snapshot;job.state="done";return json({ok:true});
}
return json({error:"NOT_FOUND"},404);
}});