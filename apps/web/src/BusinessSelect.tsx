import type {SelectHTMLAttributes} from 'react';
import BoundedSelect,{businessOptions} from './BoundedSelect';

type Props=Omit<SelectHTMLAttributes<HTMLSelectElement>,'onChange'> & {onChange?:(event:{target:{value:string}})=>void;portal?:string};
export default function BusinessSelect({portal,...props}:Props){
 const options=businessOptions(props.children);
 if(options.length<=8)return <select {...props}>{options}</select>;
 return <BoundedSelect {...props} portal={portal}>{options}</BoundedSelect>;
}
