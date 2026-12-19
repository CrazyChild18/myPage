<script setup lang="ts">
import { onLaunch } from '@dcloudio/uni-app'
import { useAuthStore } from '@/stores/auth'
onLaunch(() => {
  useAuthStore().restore()
})
</script>
<style lang="scss">
@import './styles/base.scss';
</style>
