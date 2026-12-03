// Exercise the production JavaScript observer without a remote browser or site.
const fs = require('fs'), assert = require('assert');
const script = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
let state, callbacks, connected;
function setup() {
  state={ready:false,deleted:false};callbacks=[];connected=0;
  global.window={};global.location={href:'https://example.test/document/123/test'};
  global.getComputedStyle=()=>({display:'block',visibility:'visible'});
  global.document={
    title:'Test',body:{get innerText(){return state.deleted?'The document Test has been deleted.':''}},
    querySelector(selector){
      if(selector.startsWith('script') && state.ready)return {textContent:JSON.stringify({wordDocument:{id:123,title:'Test',page_count:2}})};
      return null;
    },
    querySelectorAll(selector){
      if(selector.startsWith('h1'))return state.deleted?[{textContent:'Deletion notice',getBoundingClientRect:()=>({width:100,height:20})}]:[];
      return state.ready?[{id:'outer_page_1'},{id:'outer_page_2'}]:[];
    }
  };
  global.MutationObserver=class {
    constructor(callback){this.callback=callback;this.active=false;callbacks.push(callback)}
    observe(){this.active=true;connected++}
    disconnect(){if(this.active){this.active=false;connected--}}
  };
}
const wait=eval('('+script+')');
(async()=>{
  setup();state.ready=true;
  assert.equal((await wait(1000)).expected,2);assert.equal(connected,0);
  setup();const pending=wait(1000);state.ready=true;callbacks[0]();
  assert.equal((await pending).id,'123');assert.equal(connected,0);
  setup();const deleted=wait(1000);state.deleted=true;callbacks[0]();
  assert.equal((await deleted).deleted,true);assert.equal(connected,0);
  setup();await assert.rejects(wait(5),/PAGE_MANIFEST_NOT_READY/);assert.equal(connected,0);
  setup();const cancelled=wait(1000);window.__hitelCancelMetadata();
  assert.equal((await cancelled).cancelled,true);assert.equal(connected,0);
  assert.equal(window.__hitelCancelMetadata,undefined);
  console.log('METADATA_OBSERVER_OK: immediate, DOM event, deletion, timeout, cancellation');
})().catch(e=>{console.error(e);process.exitCode=1});
