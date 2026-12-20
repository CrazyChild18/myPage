<script setup lang="ts">
import { onLaunch } from '@dcloudio/uni-app'
import { useAuthStore } from '@/stores/auth'
onLaunch(() => {
  useAuthStore().restore()
})
</script>
<style lang="scss">
@import './styles/base.scss';
/* #ifdef H5 */
/* The desktop time wheel is 300px wide even in a half-width form column.
   uni-app moves its popup outside the editor and writes left inline. */
@media (min-width: 500px) and (min-height: 500px) {
  .uni-time-select .uni-picker-custom.uni-picker-toggle {
    width: 300px !important;
    right: 32px;
    left: auto !important;
  }
}
/* #endif */
</style>
